import re
from difflib import SequenceMatcher

from django.db.models import Count, Q

from apps.knowledge.models import Document
from apps.knowledge.services.category_service import UNCATEGORIZED_NAME, category_display
from apps.knowledge.services.llm import call_llm_required, llm_available

OPTIMIZE_SUMMARY_SYSTEM_PROMPT = (
    '你是知识库编辑专家，擅长为文档撰写准确、简洁、可检索的结构化摘要。'
    '摘要应保留核心概念与结论，100~200 字为宜。'
)

OPTIMIZE_SUMMARY_USER_PROMPT = """请为以下文档生成或优化摘要。

文档标题：{title}

文档内容：
{content}

只输出摘要正文，不要标题或前缀。"""


def extractive_summary(text: str, max_sentences: int = 5) -> str:
    sentences = re.split(r'[。！？.!?]\s*', text)
    sentences = [s.strip() for s in sentences if len(s.strip()) > 10]
    if not sentences:
        return text[:500] if text else ''

    word_freq: dict[str, int] = {}
    for sent in sentences:
        for word in re.findall(r'[\u4e00-\u9fff]{2,}|[a-zA-Z]{3,}', sent.lower()):
            word_freq[word] = word_freq.get(word, 0) + 1

    scored = []
    for i, sent in enumerate(sentences):
        score = sum(word_freq.get(w, 0) for w in re.findall(r'[\u4e00-\u9fff]{2,}|[a-zA-Z]{3,}', sent.lower()))
        scored.append((score / (i + 1) ** 0.1, sent))

    scored.sort(reverse=True)
    top = [s for _, s in scored[:max_sentences]]
    top.sort(key=lambda s: sentences.index(s) if s in sentences else 0)
    return '。'.join(top) + '。'


def optimize_document_summary(document: Document) -> tuple[str, bool]:
    text = document.markdown_content or document.raw_content or ''
    if not text.strip():
        raise ValueError('文档内容为空，无法生成摘要')
    user_prompt = OPTIMIZE_SUMMARY_USER_PROMPT.format(
        title=document.title,
        content=text[:8000],
    )
    summary = call_llm_required(OPTIMIZE_SUMMARY_SYSTEM_PROMPT, user_prompt)
    document.summary = summary
    document.save(update_fields=['summary', 'updated_at'])
    invalidate_optimize_cache(document)
    return summary, True


def batch_optimize_summaries(document_ids: list[int] | None = None) -> dict:
    qs = Document.objects.filter(status='ready')
    if document_ids:
        qs = qs.filter(id__in=document_ids)
    else:
        qs = qs.filter(Q(summary='') | Q(summary__isnull=True))

    updated = 0
    for doc in qs[:30]:
        optimize_document_summary(doc)
        updated += 1
    return {'updated': updated, 'used_llm_count': updated}


def find_duplicates(threshold: float = 0.65) -> list[dict]:
    docs = list(Document.objects.filter(status='ready').values('id', 'title', 'summary', 'raw_content'))
    pairs = []
    for i, a in enumerate(docs):
        text_a = (a['summary'] or a['raw_content'] or '')[:1000]
        for b in docs[i + 1:]:
            text_b = (b['summary'] or b['raw_content'] or '')[:1000]
            if not text_a or not text_b:
                continue
            ratio = SequenceMatcher(None, text_a, text_b).ratio()
            if ratio >= threshold:
                pairs.append({
                    'doc_a': {'id': a['id'], 'title': a['title']},
                    'doc_b': {'id': b['id'], 'title': b['title']},
                    'similarity': round(ratio, 3),
                    'suggestion': '内容高度相似，建议合并、归档或保留其一并建立关联',
                })
    pairs.sort(key=lambda x: x['similarity'], reverse=True)
    return pairs[:20]


def _health_from_suggestions(suggestions: list[dict]) -> int:
    penalty = sum(25 if s['level'] == 'warning' else 12 for s in suggestions)
    return max(0, min(100, 100 - penalty))


def get_or_compute_optimize_snapshot(document: Document, force: bool = False) -> dict:
    """获取文档优化诊断快照；文档未变更时直接读缓存。"""
    cache = document.optimize_cache or {}
    updated_key = document.updated_at.isoformat()
    if not force and cache.get('doc_updated_at') == updated_key and 'suggestions' in cache:
        return cache

    suggestions = suggest_improvements(document)
    snapshot = {
        'doc_updated_at': updated_key,
        'health_score': _health_from_suggestions(suggestions),
        'suggestions': suggestions,
    }
    document.optimize_cache = snapshot
    document.save(update_fields=['optimize_cache'])
    return snapshot


def invalidate_optimize_cache(document: Document) -> None:
    if document.optimize_cache:
        document.optimize_cache = {}
        document.save(update_fields=['optimize_cache'])


def suggest_improvements(document: Document) -> list[dict]:
    suggestions: list[dict] = []
    text = document.markdown_content or document.raw_content or ''
    cat_name, _, _ = category_display(document)

    if len(text) < 100:
        suggestions.append({
            'level': 'warning',
            'text': '文档内容较短，建议补充更多细节或上下文',
            'action': 'edit',
        })
    if not (document.summary or '').strip():
        suggestions.append({
            'level': 'info',
            'text': '尚未生成摘要，建议执行摘要优化以提升检索效果',
            'action': 'summary',
        })
    if document.tags.count() == 0:
        suggestions.append({
            'level': 'info',
            'text': '未设置标签，建议在「知识组织」中提取标签',
            'action': 'organize',
        })
    if cat_name == UNCATEGORIZED_NAME:
        suggestions.append({
            'level': 'warning',
            'text': '文档仍为「未分类」，建议使用智能分类或手动设置分类',
            'action': 'organize',
        })
    if len(text) > 5000 and document.chunk_count < 3:
        suggestions.append({
            'level': 'warning',
            'text': '长文档分块较少，可能影响检索精度，建议重新处理文档',
            'action': 'reprocess',
        })

    headings = len(re.findall(r'^#{1,3}\s', text, re.MULTILINE))
    if document.file_type in ('md', 'markdown', '') and len(text) > 200 and headings == 0:
        suggestions.append({
            'level': 'info',
            'text': 'Markdown 缺少标题层级，建议添加 # 标题以改善结构',
            'action': 'edit',
        })

    return suggestions


def document_health_score(document: Document) -> int:
    snapshot = get_or_compute_optimize_snapshot(document)
    return snapshot['health_score']


def list_optimize_documents() -> list[dict]:
    docs = (
        Document.objects.filter(status='ready')
        .select_related('category')
        .prefetch_related('tags')
        .order_by('-updated_at')[:100]
    )
    items = []
    for doc in docs:
        cat_name, cat_id, cat_color = category_display(doc)
        snapshot = get_or_compute_optimize_snapshot(doc)
        issues = snapshot['suggestions']
        items.append({
            'id': doc.id,
            'title': doc.title,
            'category': cat_name,
            'category_id': cat_id,
            'category_color': cat_color,
            'issue_count': len(issues),
            'health_score': snapshot['health_score'],
            'has_summary': bool((doc.summary or '').strip()),
            'summary': (doc.summary or '').strip(),
            'summary_preview': (doc.summary or '')[:120],
            'updated_at': doc.updated_at.strftime('%Y-%m-%d %H:%M'),
            'cached': True,
        })
    return items


def get_optimize_overview() -> dict:
    ready = Document.objects.filter(status='ready')
    no_summary = ready.filter(Q(summary='') | Q(summary__isnull=True)).count()
    uncategorized = ready.filter(category__name=UNCATEGORIZED_NAME).count()
    no_tags = ready.annotate(tag_count=Count('tags')).filter(tag_count=0).count()
    avg_health = 0
    docs = list(ready.select_related('category').prefetch_related('tags')[:50])
    if docs:
        scores = [get_or_compute_optimize_snapshot(d)['health_score'] for d in docs]
        avg_health = round(sum(scores) / len(scores))

    return {
        'total_ready': ready.count(),
        'missing_summary': no_summary,
        'uncategorized': uncategorized,
        'no_tags': no_tags,
        'duplicate_pairs': None,
        'avg_health': avg_health,
        'llm_available': llm_available(),
    }

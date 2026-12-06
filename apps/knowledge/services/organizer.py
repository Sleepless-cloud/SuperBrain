import json
import logging
import re
from collections import Counter

from django.db.models import Q

from apps.knowledge.models import Document, KnowledgeLink, Tag, Category
from apps.knowledge.services.category_service import (
    UNCATEGORIZED_NAME,
    get_uncategorized_category,
)
from apps.knowledge.services.llm import AGENT_FAILED, call_llm, call_llm_required, llm_available, require_llm

logger = logging.getLogger(__name__)

DISCOVER_LINKS_SYSTEM_PROMPT = (
    '你是知识图谱构建专家，擅长发现文档之间的语义关联。'
    '请基于文档主题与内容摘要判断关联，不要编造无关联系。'
)

DISCOVER_LINKS_USER_PROMPT = """以下是一组文档的摘要，请分析哪些文档之间存在明显的知识关联。

文档列表：
{doc_entries}

请以 JSON 数组格式输出关联，每条包含：
- source_id: 源文档 ID（整数，表示关联起点或前置知识）
- target_id: 目标文档 ID（整数，表示关联终点或后续知识）
- link_type: 关联类型，取 prerequisite（前置知识）| application（应用延伸）| contrast（对比辨析）| extension（概念扩展）| related（主题相关）之一
- strength: 关联强度 0.3~1.0
- bridge_concept: 连接两者的核心概念（10字以内）
- reason: 一句话概括关联（25字以内）
- explanation: 具体说明两者如何联系、互相支撑（80-150字）

只输出存在明显关联的文档对，无关联的不输出。不要重复（A-B 与 B-A 只保留一条）。只输出 JSON，不要其他文字。"""


STOP_WORDS = {
    '的', '了', '是', '在', '和', '与', '或', '及', '等', '这', '那', '有', '为',
    'the', 'a', 'an', 'and', 'or', 'is', 'are', 'was', 'were', 'to', 'of', 'in', 'for',
}


def extract_keywords(text: str, top_n: int = 8) -> list[str]:
    words = re.findall(r'[\u4e00-\u9fff]{2,}|[a-zA-Z]{3,}', text.lower())
    filtered = [w for w in words if w not in STOP_WORDS]
    counter = Counter(filtered)
    return [w for w, _ in counter.most_common(top_n)]


def auto_tag_document(document: Document) -> list[str]:
    text = f'{document.title} {document.raw_content or document.summary}'
    keywords = extract_keywords(text, top_n=6)
    tag_names = []
    for kw in keywords:
        tag, _ = Tag.objects.get_or_create(name=kw[:50])
        document.tags.add(tag)
        tag_names.append(tag.name)
    return tag_names


def suggest_category(document: Document) -> Category | None:
    """根据文档内容匹配已有分类（不自动创建新分类）。"""
    categories = list(Category.objects.exclude(name=UNCATEGORIZED_NAME))
    return match_category_by_content(document, categories)


def match_category_by_content(document: Document, categories: list[Category]) -> Category | None:
    if not categories:
        return None
    text = f'{document.title} {document.summary or ""} {(document.raw_content or "")[:800]}'.lower()
    best_cat = None
    best_score = 0
    for cat in categories:
        score = 0
        if cat.name.lower() in text:
            score += 8
        for token in re.findall(r'[\u4e00-\u9fff]{2,}|[a-zA-Z]{3,}', cat.name.lower()):
            if token in text:
                score += 3
        if cat.description:
            desc = cat.description.lower()
            if desc in text:
                score += 5
            for token in re.findall(r'[\u4e00-\u9fff]{2,}', desc):
                if token in text:
                    score += 2
        if score > best_score:
            best_score = score
            best_cat = cat
    if best_score >= 3:
        return best_cat
    if len(categories) == 1:
        return categories[0]
    return None


def build_knowledge_links(document: Document, min_strength: float = 0.3) -> int:
    """Discover links between documents based on shared tags and keywords."""
    created = 0
    doc_tags = set(document.tags.values_list('name', flat=True))
    doc_keywords = set(extract_keywords(document.raw_content or document.title, top_n=15))

    others = Document.objects.filter(status='ready').exclude(id=document.id)
    for other in others:
        other_tags = set(other.tags.values_list('name', flat=True))
        other_keywords = set(extract_keywords(other.raw_content or other.title, top_n=15))

        shared_tags = doc_tags & other_tags
        shared_kw = doc_keywords & other_keywords
        strength = (len(shared_tags) * 0.15 + len(shared_kw) * 0.08)
        if strength < min_strength:
            continue

        reason_parts = []
        if shared_tags:
            reason_parts.append(f'共享标签: {", ".join(list(shared_tags)[:3])}')
        if shared_kw:
            reason_parts.append(f'共享关键词: {", ".join(list(shared_kw)[:3])}')

        link, was_created = KnowledgeLink.objects.update_or_create(
            source=document,
            target=other,
            link_type='related',
            defaults={
                'strength': min(strength, 1.0),
                'reason': '; '.join(reason_parts),
            },
        )
        if was_created:
            created += 1

        reverse, rev_created = KnowledgeLink.objects.update_or_create(
            source=other,
            target=document,
            link_type='related',
            defaults={
                'strength': min(strength, 1.0),
                'reason': '; '.join(reason_parts),
            },
        )
        if rev_created:
            created += 1

    return created


def _document_blurb(doc: Document, max_len: int = 180) -> str:
    text = doc.summary or doc.raw_content or doc.markdown_content or doc.title
    text = re.sub(r'\s+', ' ', text).strip()
    return text[:max_len]


def _parse_link_json(raw: str, valid_ids: set[int]) -> list[dict]:
    if not raw:
        return []
    text = raw.strip()
    match = re.search(r'\[[\s\S]*\]', text)
    if match:
        text = match.group(0)
    try:
        items = json.loads(text)
    except json.JSONDecodeError:
        logger.warning('Agent 关联 JSON 解析失败')
        return []
    links = []
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            source_id = int(item.get('source_id'))
            target_id = int(item.get('target_id'))
        except (TypeError, ValueError):
            continue
        if source_id == target_id or source_id not in valid_ids or target_id not in valid_ids:
            continue
        strength = float(item.get('strength', 0.5))
        strength = max(0.3, min(strength, 1.0))
        reason = str(item.get('reason', 'Agent 发现语义关联'))[:255]
        link_type = str(item.get('link_type', 'related'))
        valid_types = {t[0] for t in KnowledgeLink.LINK_TYPES}
        if link_type not in valid_types:
            link_type = 'related'
        links.append({
            'source_id': source_id,
            'target_id': target_id,
            'strength': strength,
            'reason': reason,
            'link_type': link_type,
            'bridge_concept': str(item.get('bridge_concept', ''))[:100],
            'explanation': str(item.get('explanation', ''))[:2000],
        })
    return links


def discover_links_with_agent(documents: list[Document]) -> int:
    """使用 Agent 分析文档语义关联并写入 KnowledgeLink。"""
    docs = [d for d in documents if d.status == 'ready']
    if len(docs) < 2:
        return 0

    require_llm()
    valid_ids = {d.id for d in docs}
    entries = []
    for doc in docs[:40]:
        entries.append(f'- ID:{doc.id} 《{doc.title}》: {_document_blurb(doc)}')
    user_prompt = DISCOVER_LINKS_USER_PROMPT.format(doc_entries='\n'.join(entries))
    result = call_llm_required(DISCOVER_LINKS_SYSTEM_PROMPT, user_prompt)
    parsed = _parse_link_json(result, valid_ids)
    if not parsed:
        raise ValueError(AGENT_FAILED)

    created = 0
    for item in parsed:
        source = Document.objects.filter(id=item['source_id']).first()
        target = Document.objects.filter(id=item['target_id']).first()
        if not source or not target:
            continue
        for src, tgt in ((source, target), (target, source)):
            _, was_created = KnowledgeLink.objects.update_or_create(
                source=src,
                target=tgt,
                link_type=item.get('link_type', 'related'),
                defaults={
                    'strength': item['strength'],
                    'reason': item['reason'],
                    'bridge_concept': item.get('bridge_concept', ''),
                    'explanation': item.get('explanation', ''),
                },
            )
            if was_created:
                created += 1
    return created


def organize_document_links(documents: list[Document] | None = None) -> int:
    """规则 + Agent 混合发现文档关联。"""
    docs = list(documents or Document.objects.filter(status='ready'))
    count = 0
    for doc in docs:
        count += build_knowledge_links(doc)
    count += discover_links_with_agent(docs)
    return count


def get_knowledge_relations(
    category_id: int | None = None,
    document_id: int | None = None,
    tag: str | None = None,
    min_strength: float = 0.0,
    link_limit: int = 120,
    doc_limit: int = 200,
) -> dict:
    """返回结构化关联数据，供前端列表/表格展示。"""
    min_strength = max(0.0, min(float(min_strength or 0), 1.0))
    link_limit = max(1, min(int(link_limit or 120), 300))
    doc_limit = max(1, min(int(doc_limit or 200), 500))

    docs_qs = Document.objects.filter(status='ready').prefetch_related('tags', 'category')
    if category_id:
        docs_qs = docs_qs.filter(category_id=category_id)
    if tag:
        docs_qs = docs_qs.filter(tags__name=tag).distinct()
    docs = list(docs_qs.order_by('title')[:doc_limit])
    doc_ids = {d.id for d in docs}

    links_qs = KnowledgeLink.objects.filter(
        source_id__in=doc_ids,
        target_id__in=doc_ids,
        strength__gte=min_strength,
    ).select_related('source', 'target', 'source__category', 'target__category')

    if document_id and document_id in doc_ids:
        links_qs = links_qs.filter(Q(source_id=document_id) | Q(target_id=document_id))

    seen_pairs: set[tuple[int, int]] = set()
    links: list[dict] = []
    linked_doc_ids: set[int] = set()

    for link in links_qs.order_by('-strength')[: link_limit * 2]:
        pair = (min(link.source_id, link.target_id), max(link.source_id, link.target_id))
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        linked_doc_ids.add(pair[0])
        linked_doc_ids.add(pair[1])
        links.append({
            'id': link.id,
            'source_id': link.source_id,
            'source_title': link.source.title,
            'source_category': link.source.category.name if link.source.category else '未分类',
            'target_id': link.target_id,
            'target_title': link.target.title,
            'target_category': link.target.category.name if link.target.category else '未分类',
            'strength': round(link.strength, 2),
            'strength_pct': int(round(link.strength * 100)),
            'reason': link.reason or '内容相关',
            'link_type': link.link_type,
            'link_type_label': link.get_link_type_display(),
            'bridge_concept': link.bridge_concept or '',
            'explanation': link.explanation or '',
            'has_insight': bool(link.explanation),
        })
        if len(links) >= link_limit:
            break

    doc_link_counts: Counter[int] = Counter()
    for item in links:
        doc_link_counts[item['source_id']] += 1
        doc_link_counts[item['target_id']] += 1

    documents = []
    for doc in docs:
        documents.append({
            'id': doc.id,
            'title': doc.title,
            'category': doc.category.name if doc.category else '未分类',
            'category_id': doc.category_id,
            'tags': list(doc.tags.values_list('name', flat=True)[:8]),
            'link_count': doc_link_counts.get(doc.id, 0),
            'summary': _document_blurb(doc, max_len=100),
        })
    documents.sort(key=lambda d: (-d['link_count'], d['title']))

    tag_doc_map: dict[str, list[int]] = {}
    for doc in docs:
        for tag_name in doc.tags.values_list('name', flat=True):
            tag_doc_map.setdefault(tag_name, []).append(doc.id)

    tag_items = []
    for tag_name, tdoc_ids in tag_doc_map.items():
        related_tags: Counter[str] = Counter()
        doc_set = set(tdoc_ids)
        for doc in docs:
            if doc.id not in doc_set:
                continue
            for other in doc.tags.values_list('name', flat=True):
                if other != tag_name:
                    related_tags[other] += 1
        tag_items.append({
            'name': tag_name,
            'doc_count': len(doc_set),
            'related_tags': [
                {'name': n, 'count': c}
                for n, c in related_tags.most_common(5)
            ],
        })
    tag_items.sort(key=lambda t: (-t['doc_count'], t['name']))

    strengths = [item['strength'] for item in links]
    avg_strength = round(sum(strengths) / len(strengths), 2) if strengths else 0.0

    focus = None
    if document_id:
        focus_doc = next((d for d in documents if d['id'] == document_id), None)
        if focus_doc:
            focus_relations = []
            for item in links:
                if item['source_id'] == document_id:
                    focus_relations.append({**item, 'peer_id': item['target_id'], 'peer_title': item['target_title'], 'direction': 'out'})
                elif item['target_id'] == document_id:
                    focus_relations.append({**item, 'peer_id': item['source_id'], 'peer_title': item['source_title'], 'direction': 'in'})
            focus = {'document': focus_doc, 'relations': focus_relations}

    tag_focus = None
    if tag:
        tag_entry = next((t for t in tag_items if t['name'] == tag), None)
        if tag_entry:
            tag_focus = {
                'tag': tag_entry,
                'documents': [d for d in documents if d['id'] in set(tag_doc_map.get(tag, []))],
            }

    total_links = KnowledgeLink.objects.filter(
        source_id__in=doc_ids,
        target_id__in=doc_ids,
        strength__gte=min_strength,
    ).count()

    return {
        'stats': {
            'documents': len(docs),
            'links': len(links),
            'total_links': total_links,
            'tags': len(tag_items),
            'linked_documents': len(linked_doc_ids),
            'avg_strength': avg_strength,
        },
        'links': links,
        'documents': documents,
        'tags': tag_items[:80],
        'focus': focus,
        'tag_focus': tag_focus,
        'filters': {
            'category_id': category_id,
            'document_id': document_id,
            'tag': tag,
            'min_strength': min_strength,
        },
        'used_agent': llm_available(),
        'llm_available': llm_available(),
    }


SMART_CLASSIFY_SYSTEM_PROMPT = (
    '你是知识分类专家。必须且只能从用户提供的分类名称列表中选择，'
    'category_name 必须与列表中的名称完全一致，禁止输出列表以外的分类名。'
)

SMART_CLASSIFY_USER_PROMPT = """可选分类（category_name 必须完全等于以下某一项，不要选择「未分类」）：
{categories}

待分类文档：
{documents}

请为每篇待分类文档选择最合适的一个分类，输出 JSON 数组：
[
  {{"doc_id": 1, "category_name": "{example_name}", "reason": "简要理由"}}
]

只输出 JSON，不要其他文字。"""

SMART_CLASSIFY_BATCH_SIZE = 6


def _strip_json_payload(raw: str) -> str:
    text = (raw or '').strip()
    if text.startswith('```'):
        text = re.sub(r'^```(?:json)?\s*', '', text)
        text = re.sub(r'\s*```$', '', text)
    match = re.search(r'\[[\s\S]*\]', text)
    return match.group(0) if match else text


def resolve_category_name(name: str, categories: list[Category]) -> Category | None:
    name = (name or '').strip()
    if not name:
        return None
    name_to_cat = {c.name: c for c in categories}
    if name in name_to_cat:
        return name_to_cat[name]
    lower = name.lower()
    for cat in categories:
        if cat.name.lower() == lower:
            return cat
    for cat in categories:
        if name in cat.name or cat.name in name:
            return cat
    if len(categories) == 1:
        return categories[0]
    return None


def _parse_classify_json(
    raw: str,
    valid_doc_ids: set[int],
    categories: list[Category],
) -> list[dict]:
    if not raw:
        return []
    try:
        items = json.loads(_strip_json_payload(raw))
    except json.JSONDecodeError:
        logger.warning('智能分类 JSON 解析失败: %s', (raw or '')[:200])
        return []
    if not isinstance(items, list):
        return []

    results = []
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            doc_id = int(item.get('doc_id'))
        except (TypeError, ValueError):
            continue
        if doc_id not in valid_doc_ids:
            continue
        cat = resolve_category_name(str(item.get('category_name', '')).strip(), categories)
        if not cat:
            continue
        results.append({
            'doc_id': doc_id,
            'category_name': cat.name,
            'reason': str(item.get('reason', ''))[:120],
        })
    return results


def _classify_docs_with_llm(
    docs: list[Document],
    categories: list[Category],
) -> list[dict]:
    if not docs:
        return []

    cat_lines = '\n'.join(f'- {c.name}' for c in categories)
    doc_lines = '\n'.join(
        f'- ID:{d.id} 《{d.title}》: {_document_blurb(d, max_len=120)}' for d in docs
    )
    example_name = categories[0].name
    user_prompt = SMART_CLASSIFY_USER_PROMPT.format(
        categories=cat_lines,
        documents=doc_lines,
        example_name=example_name,
    )
    result = call_llm_required(
        SMART_CLASSIFY_SYSTEM_PROMPT,
        user_prompt,
        temperature=0.2,
        max_tokens=2048,
    )
    valid_doc_ids = {d.id for d in docs}
    return _parse_classify_json(result, valid_doc_ids, categories)


def _apply_classifications(
    parsed: list[dict],
    categories: list[Category],
    unc: Category,
) -> tuple[int, list[dict]]:
    name_to_cat = {c.name: c for c in categories}
    classified = 0
    details: list[dict] = []
    seen_ids: set[int] = set()

    for item in parsed:
        doc_id = item['doc_id']
        if doc_id in seen_ids:
            continue
        doc = Document.objects.filter(id=doc_id, category=unc, status='ready').first()
        cat = name_to_cat.get(item['category_name'])
        if not doc or not cat:
            continue
        doc.category = cat
        doc.save(update_fields=['category', 'updated_at'])
        classified += 1
        seen_ids.add(doc_id)
        details.append({
            'doc_id': doc.id,
            'title': doc.title,
            'category': cat.name,
            'reason': item.get('reason', ''),
        })
    return classified, details


def smart_classify_uncategorized(batch_size: int = SMART_CLASSIFY_BATCH_SIZE) -> dict:
    """分批对未分类文档进行智能分类，每批单独调用 LLM 以避免超时。"""
    unc = get_uncategorized_category()
    total_pending = Document.objects.filter(status='ready', category=unc).count()
    if total_pending == 0:
        return {
            'classified': 0,
            'total': 0,
            'remaining': 0,
            'done': True,
            'used_llm': True,
            'details': [],
            'message': '没有待分类的文档',
        }

    categories = list(Category.objects.exclude(name=UNCATEGORIZED_NAME).order_by('name'))
    if not categories:
        raise ValueError('请先创建至少一个自定义分类（除「未分类」外）')

    require_llm()

    batch_size = max(1, min(int(batch_size or SMART_CLASSIFY_BATCH_SIZE), 12))
    docs = list(
        Document.objects.filter(status='ready', category=unc)
        .order_by('title')[:batch_size]
    )

    parsed = _classify_docs_with_llm(docs, categories)

    classified, details = _apply_classifications(parsed, categories, unc)
    remaining = Document.objects.filter(status='ready', category=unc).count()
    done = remaining == 0

    message = ''
    if classified == 0 and docs:
        names = '、'.join(c.name for c in categories)
        message = f'本批未能自动分类，请确认已创建合适分类（当前可选：{names}）'

    return {
        'classified': classified,
        'total': len(docs),
        'remaining': remaining,
        'total_pending': total_pending,
        'done': done,
        'used_llm': True,
        'details': details,
        'message': message,
    }

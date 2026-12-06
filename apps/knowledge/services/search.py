import re
import math
from collections import Counter
from typing import Any

from apps.knowledge.models import Document, DocumentChunk
from apps.knowledge.services.category_service import category_display


def _highlight_snippet(content: str, query: str, fragment_size: int = 150) -> str:
    query = query.strip()
    if not query or not content:
        return content[:fragment_size]
    lower_content = content.lower()
    lower_query = query.lower()
    pos = lower_content.find(lower_query)
    if pos < 0:
        return content[:fragment_size]
    start = max(0, pos - fragment_size // 2)
    end = min(len(content), start + fragment_size)
    snippet = content[start:end]
    if start > 0:
        snippet = '...' + snippet
    if end < len(content):
        snippet = snippet + '...'
    pattern = re.compile(re.escape(query), re.IGNORECASE)
    return pattern.sub(lambda m: f'<em>{m.group()}</em>', snippet)


def _find_in_source(source: str, needle: str) -> int:
    needle = needle.strip()
    if not needle or not source:
        return -1
    pos = source.find(needle)
    if pos >= 0:
        return pos
    pos = source.lower().find(needle.lower())
    if pos >= 0:
        return pos
    parts = [p for p in re.split(r'\s+', needle) if p]
    if parts:
        pattern = r'\s+'.join(re.escape(p) for p in parts)
        match = re.search(pattern, source, re.IGNORECASE)
        if match:
            return match.start()
    return -1


def locate_chunk_in_document(document: Document, chunk: DocumentChunk, query: str = '') -> dict[str, Any]:
    """在原文中定位分块位置，供检索结果跳转使用。"""
    source = document.markdown_content or document.raw_content or ''
    if not source:
        return {'char_offset': 0, 'anchor': query or ''}

    query = (query or '').strip()

    # 先定位这个块，避免同一关键词在其他段落出现时跳到错误位置。
    chunk_pos = _find_in_source(source, chunk.content)
    if chunk_pos >= 0:
        within = _find_in_source(chunk.content, query) if query else -1
        return {
            'char_offset': chunk_pos + max(0, within),
            'anchor': query if within >= 0 else chunk.content[:40],
        }

    if query:
        pos = _find_in_source(source, query)
        if pos >= 0:
            return {'char_offset': pos, 'anchor': query}

    plain = re.sub(r'[#*`_\[\]()]+', ' ', chunk.content)
    plain = re.sub(r'\s+', ' ', plain).strip()
    for length in (40, 30, 20, 12):
        segment = plain[:length]
        if len(segment) < 4:
            continue
        pos = _find_in_source(source, segment)
        if pos >= 0:
            return {'char_offset': pos, 'anchor': segment}

    return {'char_offset': 0, 'anchor': plain[:20] if plain else query}


_STOP_TERMS = set('什么 哪些 如何 为什么 怎么 是否 可以 进行 请问 介绍 解释 总结 一个 一种 以及 其中 的是 有哪些 是什么 有什么'.split())


def query_terms(query: str) -> list[str]:
    """英文单词 + 中文二元组，使无空格的中文问题也能匹配文档。"""
    terms = []
    for token in re.findall(r'[a-zA-Z0-9_]+|[\u4e00-\u9fff]+', query.lower()[:1000]):
        if re.fullmatch(r'[\u4e00-\u9fff]+', token):
            if len(token) == 1:
                terms.append(token)
            else:
                terms.extend(token[i:i + 2] for i in range(len(token) - 1))
        else:
            terms.append(token)
    return list(dict.fromkeys(t for t in terms if t not in _STOP_TERMS))[:64]


class SearchService:
    """基于 Django 数据库（DocumentChunk）的全文检索，与知识库共用同一数据源。"""

    def search(
        self,
        query: str,
        top_k: int = 10,
        category: str = '',
        tags: list[str] | None = None,
        document_ids: list[int] | None = None,
        include_memory_context: bool = False,
    ) -> list[dict[str, Any]]:
        query = query.strip()
        if not query:
            return []
        terms = query_terms(query)
        if not terms:
            return []

        qs = DocumentChunk.objects.filter(document__status='ready').select_related(
            'document', 'document__category',
        ).prefetch_related('document__tags')
        if include_memory_context:
            qs = qs.select_related('document__memory_trace')
        if document_ids is not None:
            qs = qs.filter(document_id__in=document_ids)

        if category:
            qs = qs.filter(document__category__name=category)
        if tags:
            for tag in tags:
                qs = qs.filter(document__tags__name=tag)

        # 小型个人知识库直接计算词频，避免额外服务与索引不同步。
        chunks = list(qs)
        if not chunks:
            return []
        avg_length = sum(max(1, len(c.content)) for c in chunks) / len(chunks)
        frequencies = []
        for chunk in chunks:
            body = chunk.content.lower()
            title = chunk.document.title.lower()
            tag_text = ' '.join(t.name for t in chunk.document.tags.all()).lower()
            trace = getattr(chunk.document, 'memory_trace', None) if include_memory_context else None
            context = (' '.join(trace.cues) + ' ' + trace.context + ' ' + trace.source_url + ' ' +
                       ' '.join(trace.structured.get('cues', []))).lower() if trace else ''
            frequencies.append({
                term: body.count(term) + 3 * title.count(term) + 2 * tag_text.count(term) + 2 * context.count(term)
                for term in terms
            })
        df = Counter(term for freq in frequencies for term, count in freq.items() if count)

        scored: list[dict[str, Any]] = []
        for chunk, freq in zip(chunks, frequencies):
            doc = chunk.document
            trace = getattr(doc, 'memory_trace', None) if include_memory_context else None
            tag_names = [t.name for t in doc.tags.all()]
            score = 0.0
            for term, tf in freq.items():
                if not tf:
                    continue
                idf = math.log(1 + (len(chunks) - df[term] + 0.5) / (df[term] + 0.5))
                score += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * len(chunk.content) / avg_length))
            coverage = sum(bool(tf) for tf in freq.values()) / len(terms)
            score *= coverage
            if score <= 0:
                continue
            cat_name, _, _ = category_display(doc)
            location = locate_chunk_in_document(doc, chunk, query)
            scored.append({
                'score': score,
                'document_id': doc.id,
                'chunk_id': chunk.id,
                'chunk_index': chunk.chunk_index,
                'page_start': chunk.page_start,
                'query_coverage': round(coverage, 4),
                'title': doc.title,
                'content': chunk.content,
                'memory_context': ({'context': trace.context, 'encountered_at': trace.encountered_at.isoformat(),
                                    'source_url': trace.source_url} if trace else {}),
                'category': cat_name,
                'tags': tag_names,
                'highlight': _highlight_snippet(chunk.content, query),
                'char_offset': location['char_offset'],
                'anchor': location['anchor'],
            })

        scored.sort(key=lambda x: (-x['score'], x['document_id'], x['chunk_id']))
        return scored[:top_k]

    def more_like_this(self, document_id: int, top_k: int = 5) -> list[dict[str, Any]]:
        doc = Document.objects.filter(id=document_id, status='ready').first()
        if not doc:
            return []
        sample = (doc.title + ' ' + (doc.raw_content or doc.markdown_content or ''))[:500]
        hits = self.search(sample, top_k=top_k + 1)
        return [h for h in hits if h.get('document_id') != document_id][:top_k]

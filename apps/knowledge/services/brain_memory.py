"""Source-preserving capture, contextual retrieval, and explicit recall observations."""
import hashlib
import re
import uuid
from datetime import date, timedelta

from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from apps.knowledge.models import ConceptCard, Document, DocumentChunk, MemoryReview, MemoryTrace, RecallAttempt
from .parser import chunk_text
from .search import query_terms, SearchService


def capture(data):
    text = data.get('text', '')
    if not isinstance(text, str) or not 5 <= len(text.strip()) <= 50000:
        raise ValueError('请粘贴 5～50000 字符的原始内容，只有链接不足以建立记忆')
    title = data.get('title', '')
    context = data.get('context', '')
    url = data.get('source_url', '')
    kind = data.get('kind', 'concept')
    if kind not in ('person', 'concept', 'event', 'paper'):
        raise ValueError('请选择人物、知识、经历或论文')
    if not all(isinstance(x, str) for x in (title, context, url)) or len(context) > 3000 or len(url) > 1000:
        raise ValueError('标题、来源和情境格式不正确')
    if url and not re.match(r'^https?://[^\s]+$', url):
        raise ValueError('来源地址需要以 http:// 或 https:// 开头')
    try:
        day = date.fromisoformat(data.get('encountered_at') or timezone.now().date().isoformat())
    except (ValueError, TypeError):
        raise ValueError('日期格式应为 YYYY-MM-DD')
    cues = data.get('cues', [])
    if isinstance(cues, str):
        cues = re.split(r'[,，;；\n]+', cues)
    if not isinstance(cues, list) or len(cues) > 20 or any(not isinstance(c, str) or len(c) > 100 for c in cues):
        raise ValueError('最多填写 20 个线索，每个 100 字以内')
    cues = list(dict.fromkeys(c.strip() for c in cues if c.strip()))
    fingerprint = hashlib.sha256((text.strip() + '\n' + url.strip()).encode()).hexdigest()
    existing = MemoryTrace.objects.filter(fingerprint=fingerprint).first()
    if existing:
        return existing, False
    with transaction.atomic():
        doc = Document.objects.create(title=(title.strip() or text.strip().split('\n')[0])[:255],
                                      file_type='md', source='manual', raw_content=text.strip(),
                                      markdown_content=text.strip(), summary=text.strip()[:300], status='ready')
        chunks = chunk_text(text)
        DocumentChunk.objects.bulk_create([DocumentChunk(document=doc, chunk_index=i, content=c,
                                                        token_count=len(c) // 2) for i, c in enumerate(chunks)])
        doc.chunk_count = len(chunks)
        doc.save(update_fields=['chunk_count'])
        trace = MemoryTrace.objects.create(document=doc, kind=kind, context=context[:3000], source_url=url,
                                           encountered_at=day, cues=cues, fingerprint=fingerprint)
    return trace, True


def serialize_trace(trace, *, detail=False):
    doc = trace.document
    data = {'id': trace.id, 'document_id': doc.id, 'title': doc.title, 'kind': trace.kind,
            'context': trace.context, 'source_url': trace.source_url, 'date': trace.encountered_at.isoformat(),
            'cues': trace.cues, 'structured': trace.structured, 'excerpt': doc.raw_content[:280],
            'url': f'/documents/?doc={doc.id}', 'created_at': trace.created_at.isoformat()}
    if detail:
        data['text'] = doc.raw_content
        data['cards'] = list(doc.concept_cards.values('id', 'concept', 'front', 'back', 'provenance'))
    return data


def recall_search(query, *, kind='', since='', until=''):
    traces = MemoryTrace.objects.select_related('document')
    if kind:
        traces = traces.filter(kind=kind)
    for value, lookup in ((since, 'encountered_at__gte'), (until, 'encountered_at__lte')):
        if value:
            try:
                traces = traces.filter(**{lookup: date.fromisoformat(value)})
            except ValueError:
                raise ValueError('筛选日期格式不正确')
    terms = query_terms(query)
    results = []
    # Context, user cues, and AI cues are separate fields with explainable matches.
    for trace in traces[:2000]:
        fields = {'标题': trace.document.title, '当时的情境': trace.context,
                  '记忆线索': ' '.join(trace.cues) + ' ' + ' '.join(trace.structured.get('cues', [])),
                  '原始内容': trace.document.raw_content, '来源': trace.source_url}
        matches, score = [], 0
        for label, text in fields.items():
            found = [t for t in terms if t in text.lower()]
            if found:
                matches.append({'field': label, 'terms': found[:8]})
                score += len(found) * (3 if label != '原始内容' else 1)
        if query and not matches:
            continue
        item = serialize_trace(trace)
        item['matches'] = matches
        results.append((score, item))
    results.sort(key=lambda pair: (-pair[0], -date.fromisoformat(pair[1]['date']).toordinal()))
    return [item for _, item in results[:40]]


def related_sources(query, exclude_ids):
    hits = SearchService().search(query, top_k=15, include_memory_context=True)
    seen, sources = set(), []
    for hit in hits:
        if hit['document_id'] in exclude_ids or hit['document_id'] in seen or hit['query_coverage'] < .2:
            continue
        seen.add(hit['document_id'])
        sources.append({'id': f"R{hit['chunk_id']}", 'document_id': hit['document_id'],
                        'title': hit['title'], 'text': hit['content'], 'url': f"/documents/?doc={hit['document_id']}"})
    return sources[:6]


def card_data(card):
    review = getattr(card, 'review', None)
    trace = getattr(card.document, 'memory_trace', None)
    context = trace.context if trace else ''
    return {'id': card.id, 'concept': card.concept, 'front': card.front, 'back': card.back,
            'document_id': card.document_id, 'document_title': card.document.title,
            'context': context, 'encountered_at': trace.encountered_at.isoformat() if trace else '',
            'source_url': trace.source_url if trace else '', 'provenance': card.provenance,
            'hints': [card.concept, context or '想一想你是在什么情境下读到它的。',
                      card.provenance.get('quote', '')[:160] or '回到原文，找出最关键的一句话。'],
            'next_review_at': review.next_review_at.isoformat() if review else None}


def due_cards(limit=20, document_id=None, practice=False):
    qs = ConceptCard.objects.select_related('document', 'document__memory_trace', 'review')
    if not practice:
        qs = qs.filter(Q(review__next_review_at__lte=timezone.now()) | Q(review__isnull=True))
    if document_id:
        qs = qs.filter(document_id=document_id)
    return [card_data(c) for c in qs.order_by('review__next_review_at', 'id')[:limit]]


def record_review(data):
    try:
        card_id = int(data.get('card_id'))
        attempt_id = uuid.UUID(str(data.get('attempt_id')))
    except (TypeError, ValueError):
        raise ValueError('卡片与本次复习标识不正确')
    rating = data.get('rating')
    if rating not in ('again', 'hard', 'good', 'easy'):
        raise ValueError('请选择忘记、吃力、记得或熟练')
    answer = data.get('answer', '')
    if not isinstance(answer, str) or len(answer) > 6000:
        raise ValueError('回忆回答不能超过 6000 字符')
    elapsed = data.get('elapsed_ms', 0)
    if type(elapsed) is not int or not 0 <= elapsed <= 86400000:
        raise ValueError('复习时长不正确')
    with transaction.atomic():
        # Acquire SQLite's writer lock before checking the idempotency key.
        ConceptCard.objects.filter(pk=card_id).update(difficulty=F('difficulty'))
        old = RecallAttempt.objects.filter(id=attempt_id).first()
        if old:
            if old.card_id != card_id:
                raise ValueError('复习标识已被另一张卡片使用')
            return {'duplicate': True, 'interval_days': old.next_interval}
        card = ConceptCard.objects.get(id=card_id)
        review, _ = MemoryReview.objects.get_or_create(card=card, defaults={'next_review_at': timezone.now()})
        previous = review.interval_days
        quality = {'again': 1, 'hard': 3, 'good': 4, 'easy': 5}[rating]
        ease = max(1.3, review.ease_factor + .1 - (5 - quality) * (.08 + (5 - quality) * .02))
        if rating == 'again':
            interval, reps = 0, 0
        else:
            reps = review.repetitions + 1
            interval = 1 if reps == 1 else 6 if reps == 2 else max(1, round(max(1, previous) * ease))
            if rating == 'hard':
                interval = max(1, round(interval * .6))
        review.interval_days, review.repetitions, review.ease_factor = interval, reps, ease
        review.last_review_at, review.last_rating = timezone.now(), rating
        review.next_review_at = timezone.now() + (timedelta(minutes=10) if rating == 'again' else timedelta(days=interval))
        review.mastery = max(0, min(100, review.mastery + {'again': -30, 'hard': 5, 'good': 20, 'easy': 30}[rating]))
        review.save()
        RecallAttempt.objects.create(id=attempt_id, card=card, answer=answer, rating=rating,
                                     elapsed_ms=elapsed, previous_interval=previous, next_interval=interval)
    return {'duplicate': False, 'interval_days': interval, 'next_review_at': review.next_review_at.isoformat()}


def overview():
    now = timezone.now()
    attempts = RecallAttempt.objects.filter(created_at__gte=now - timedelta(days=7))
    count = attempts.count()
    return {'memories': MemoryTrace.objects.count(), 'cards': ConceptCard.objects.count(),
            'due': ConceptCard.objects.filter(Q(review__next_review_at__lte=now) | Q(review__isnull=True)).count(),
            'reviews_7d': count, 'recall_rate_7d': round(100 * attempts.filter(rating__in=['good', 'easy']).count() / count) if count else None,
            'reviewed_cards_7d': attempts.values('card_id').distinct().count()}


def save_cards(document, items, source_task):
    created = []
    with transaction.atomic():
        for item in items[:8]:
            card, is_new = ConceptCard.objects.get_or_create(document=document, front=item['front'], defaults={
                'concept': item['concept'][:120], 'back': item['back'], 'difficulty': 3,
                'provenance': {'source_id': item.get('source_id'), 'page': item.get('page'),
                               'quote': item.get('quote'), 'run_id': source_task}})
            if is_new:
                MemoryReview.objects.create(card=card, next_review_at=timezone.now())
            created.append(card.id)
    return created

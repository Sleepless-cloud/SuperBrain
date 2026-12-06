import json
import logging
import re
from datetime import timedelta

from django.db import transaction
from django.db.models import Count
from django.utils import timezone

from apps.knowledge.models import ConceptCard, Document, MemoryReview
from apps.knowledge.services.llm import AGENT_FAILED, call_llm_required, llm_available, require_llm

logger = logging.getLogger(__name__)

RATING_CHOICES = {'unknown', 'known'}
MASTERY_DELTA = {'unknown': -50, 'known': 25}
# 兼容旧版四档评分（映射到两档）
LEGACY_RATING_MAP = {
    'again': 'unknown',
    'hard': 'unknown',
    'good': 'known',
    'easy': 'known',
}


def _normalize_rating(rating: str) -> str:
    rating = (rating or '').strip()
    if rating in RATING_CHOICES:
        return rating
    return LEGACY_RATING_MAP.get(rating, '')

GENERATE_CARDS_SYSTEM = (
    '你是认知科学学习助手，擅长从学习材料中提炼高质量记忆卡片，'
    '帮助用户构建长期记忆。卡片应聚焦核心概念，避免 trivial 细节。'
)

GENERATE_CARDS_USER = """请从以下文档中抽取 {count} 张记忆卡片，用于间隔重复复习。

文档：《{title}》
内容摘要：
{content}

输出 JSON 数组，每项包含：
- concept: 核心概念名（8字以内）
- front: 回忆型问题（一句话，需主动思考才能答出）
- back: 简洁准确的答案（2-4 句或要点）
- difficulty: 难度 1-5

只输出 JSON，不要其他文字。"""


def _strip_json_array(raw: str) -> list:
    text = (raw or '').strip()
    match = re.search(r'\[[\s\S]*\]', text)
    if match:
        text = match.group(0)
    try:
        data = json.loads(text)
        return data if isinstance(data, list) else []
    except json.JSONDecodeError:
        return []


def _rule_cards_from_document(doc: Document, count: int = 3) -> list[dict]:
    """无 LLM 时从标题与摘要生成基础卡片。"""
    text = doc.summary or doc.raw_content or doc.markdown_content or doc.title
    text = re.sub(r'\s+', ' ', text).strip()
    cards = [{
        'concept': doc.title[:20],
        'front': f'《{doc.title}》的核心内容是什么？',
        'back': text[:280] + ('...' if len(text) > 280 else ''),
        'difficulty': 3,
    }]
    headings = re.findall(r'^#{1,3}\s+(.+)$', doc.markdown_content or '', re.MULTILINE)
    for heading in headings[: max(0, count - 1)]:
        cards.append({
            'concept': heading[:20],
            'front': f'请解释「{heading}」的含义或要点。',
            'back': f'该概念来自《{doc.title}》，详见文档中「{heading}」章节。',
            'difficulty': 3,
        })
    return cards[:count]


def _create_review_for_card(card: ConceptCard) -> MemoryReview:
    return MemoryReview.objects.create(
        card=card,
        mastery=0,
        ease_factor=2.5,
        interval_days=0,
        repetitions=0,
        next_review_at=timezone.now(),
    )


def generate_cards_for_document(
    document_id: int,
    count: int = 4,
    replace: bool = False,
    use_llm: bool = True,
) -> dict:
    if not use_llm:
        raise ValueError(AGENT_FAILED)
    doc = Document.objects.filter(id=document_id, status='ready').first()
    if not doc:
        raise ValueError('文档不存在或未就绪')

    count = max(1, min(int(count or 4), 8))
    existing = ConceptCard.objects.filter(document=doc).count()
    if existing >= count and not replace:
        return {'created': 0, 'total': existing, 'skipped': True, 'document_id': doc.id}

    content = (doc.summary or doc.raw_content or doc.markdown_content or doc.title)[:2000]
    require_llm()
    raw = call_llm_required(
        GENERATE_CARDS_SYSTEM,
        GENERATE_CARDS_USER.format(title=doc.title, content=content, count=count),
        temperature=0.4,
        max_tokens=2048,
    )
    items: list[dict] = []
    for item in _strip_json_array(raw):
        if not isinstance(item, dict):
            continue
        front = str(item.get('front', '')).strip()
        back = str(item.get('back', '')).strip()
        if not front or not back:
            continue
        items.append({
            'concept': str(item.get('concept', doc.title))[:120],
            'front': front,
            'back': back,
            'difficulty': max(1, min(int(item.get('difficulty', 3)), 5)),
        })

    if not items:
        raise ValueError(AGENT_FAILED)

    if replace:
        ConceptCard.objects.filter(document=doc).delete()
    created = 0
    for item in items[:count]:
        if ConceptCard.objects.filter(document=doc, front=item['front']).exists():
            continue
        card = ConceptCard.objects.create(
            document=doc,
            concept=item['concept'],
            front=item['front'],
            back=item['back'],
            difficulty=item['difficulty'],
        )
        _create_review_for_card(card)
        created += 1

    total = ConceptCard.objects.filter(document=doc).count()
    if total == 0:
        raise ValueError(AGENT_FAILED)

    return {'created': created, 'total': total, 'document_id': doc.id, 'document_title': doc.title}


def generate_cards_for_all(
    count_per_doc: int = 3,
    batch_size: int = 12,
    use_llm: bool = True,
) -> dict:
    """分批为尚无卡片的文档生成记忆卡片，避免单次请求超时。"""
    if not use_llm:
        raise ValueError(AGENT_FAILED)
    require_llm()
    batch_size = max(1, min(int(batch_size or 12), 20))
    count_per_doc = max(1, min(int(count_per_doc or 3), 8))

    pending_ids = list(
        Document.objects.filter(status='ready')
        .annotate(card_count=Count('concept_cards'))
        .filter(card_count=0)
        .order_by('title')
        .values_list('id', flat=True)[:batch_size]
    )

    total_created = 0
    failed_ids: list[int] = []
    for doc_id in pending_ids:
        try:
            result = generate_cards_for_document(doc_id, count=count_per_doc, use_llm=use_llm)
            total_created += result['created']
            if result.get('total', 0) == 0:
                failed_ids.append(doc_id)
        except Exception:
            logger.exception('generate cards failed for doc %s', doc_id)
            failed_ids.append(doc_id)

    remaining = (
        Document.objects.filter(status='ready')
        .annotate(card_count=Count('concept_cards'))
        .filter(card_count=0)
        .count()
    )

    stalled = bool(pending_ids) and total_created == 0 and remaining > 0

    return {
        'processed_documents': len(pending_ids),
        'created_cards': total_created,
        'remaining_documents': remaining,
        'total_cards': ConceptCard.objects.count(),
        'done': remaining == 0,
        'stalled': stalled,
        'failed_ids': failed_ids,
        'used_llm': use_llm,
    }


def get_memory_overview() -> dict:
    now = timezone.now()
    total_cards = ConceptCard.objects.count()
    due_count = MemoryReview.objects.filter(next_review_at__lte=now).count()
    mastered = MemoryReview.objects.filter(mastery__gte=75).count()
    avg_mastery = 0.0
    if total_cards:
        from django.db.models import Avg
        avg_mastery = round(float(MemoryReview.objects.aggregate(v=Avg('mastery'))['v'] or 0), 1)

    courses = []
    docs = Document.objects.filter(status='ready', concept_cards__isnull=False).distinct().select_related('folder')
    course_map: dict[str, dict] = {}
    for doc in docs:
        path = doc.folder.path if doc.folder else '未分类'
        course = path.split('/')[1] if doc.folder and doc.folder.parent else (doc.folder.name if doc.folder else '未分类')
        entry = course_map.setdefault(course, {'name': course, 'documents': 0, 'cards': 0, 'due': 0, 'mastery': 0.0})
        entry['documents'] += 1
        card_count = doc.concept_cards.count()
        entry['cards'] += card_count
        entry['due'] += MemoryReview.objects.filter(
            card__document=doc, next_review_at__lte=now,
        ).count()
        if card_count:
            from django.db.models import Avg
            entry['mastery'] = round(float(
                MemoryReview.objects.filter(card__document=doc).aggregate(v=Avg('mastery'))['v'] or 0
            ), 1)

    courses = sorted(course_map.values(), key=lambda c: c['name'])

    return {
        'total_cards': total_cards,
        'due_count': due_count,
        'mastered_count': mastered,
        'avg_mastery': avg_mastery,
        'courses': courses,
        'llm_available': llm_available(),
    }


def get_due_cards(limit: int = 15, course: str = '') -> list[dict]:
    now = timezone.now()
    qs = MemoryReview.objects.filter(next_review_at__lte=now).select_related(
        'card', 'card__document', 'card__document__folder',
    ).order_by('next_review_at')
    if course:
        qs = qs.filter(card__document__folder__name=course)
    cards = []
    for review in qs[: max(1, min(limit, 30))]:
        doc = review.card.document
        cards.append({
            'id': review.card.id,
            'concept': review.card.concept,
            'front': review.card.front,
            'back': review.card.back,
            'difficulty': review.card.difficulty,
            'mastery': round(review.mastery, 1),
            'document_id': doc.id,
            'document_title': doc.title,
            'course': doc.folder.path if doc.folder else '',
        })
    return cards


def submit_review(card_id: int, rating: str) -> dict:
    rating = _normalize_rating(rating)
    if rating not in RATING_CHOICES:
        raise ValueError('无效的评分')

    review = MemoryReview.objects.select_related('card').filter(card_id=card_id).first()
    if not review:
        card = ConceptCard.objects.filter(id=card_id).first()
        if not card:
            raise ValueError('卡片不存在')
        review = _create_review_for_card(card)

    score = 0 if rating == 'unknown' else 2
    now = timezone.now()

    if rating == 'unknown':
        review.repetitions = 0
        review.interval_days = 1
    else:
        if review.repetitions == 0:
            review.interval_days = 1
        elif review.repetitions == 1:
            review.interval_days = 6
        else:
            review.interval_days = max(1, round(review.interval_days * review.ease_factor))
        review.repetitions += 1

    review.ease_factor = max(
        1.3,
        review.ease_factor + (0.1 - (3 - score) * (0.08 + (3 - score) * 0.02)),
    )
    review.mastery = max(0.0, min(100.0, review.mastery + MASTERY_DELTA[rating]))
    review.last_rating = rating
    review.last_review_at = now
    review.next_review_at = now + timedelta(days=review.interval_days)
    review.save()

    return {
        'card_id': card_id,
        'mastery': round(review.mastery, 1),
        'next_review_at': review.next_review_at.strftime('%Y-%m-%d %H:%M'),
        'interval_days': review.interval_days,
    }

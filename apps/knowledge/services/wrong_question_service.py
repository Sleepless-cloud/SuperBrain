import logging
from datetime import timedelta

from django.db.models import Avg
from django.utils import timezone

from apps.knowledge.models import ConceptCard, Document, WrongQuestion

logger = logging.getLogger(__name__)

RATING_CHOICES = {'unknown', 'known'}
MASTERY_DELTA = {'unknown': -50, 'known': 25}
LEGACY_RATING_MAP = {
    'again': 'unknown',
    'hard': 'unknown',
    'good': 'known',
    'easy': 'known',
}

# 艾宾浩斯复习间隔（分钟）：5分 → 30分 → 12小时 → 1天 → 2天 → 4天 → 7天 → 15天
EBBINGHAUS_MINUTES = [5, 30, 720, 1440, 2880, 5760, 10080, 21600]

SOURCE_LABELS = {
    'memory_card': '记忆卡片',
    'generated': '内容生成',
    'exam': '出卷',
}


def _normalize_rating(rating: str) -> str:
    rating = (rating or '').strip()
    if rating in RATING_CHOICES:
        return rating
    return LEGACY_RATING_MAP.get(rating, '')


def _schedule_next(review: WrongQuestion, rating: str, now) -> None:
    score = 0 if rating == 'unknown' else 2
    if rating == 'unknown':
        review.repetitions = 0
        review.ebbinghaus_stage = 0
        review.interval_days = 0
        delta = timedelta(minutes=EBBINGHAUS_MINUTES[0])
    else:
        stage = min(review.ebbinghaus_stage + 1, len(EBBINGHAUS_MINUTES) - 1)
        review.ebbinghaus_stage = stage
        review.repetitions += 1
        minutes = EBBINGHAUS_MINUTES[stage]
        review.interval_days = max(1, minutes // 1440) if minutes >= 1440 else 0
        delta = timedelta(minutes=minutes)

    review.ease_factor = max(
        1.3,
        review.ease_factor + (0.1 - (3 - score) * (0.08 + (3 - score) * 0.02)),
    )
    review.mastery = max(0.0, min(100.0, review.mastery + MASTERY_DELTA[rating]))
    review.last_rating = rating
    review.last_review_at = now
    review.next_review_at = now + delta


def _wrong_to_dict(item: WrongQuestion, *, include_back: bool = False) -> dict:
    data = {
        'id': item.id,
        'front': item.front,
        'question_type': item.question_type,
        'question_type_label': dict(WrongQuestion.QUESTION_TYPES).get(item.question_type, item.question_type),
        'source_type': item.source_type,
        'source_label': SOURCE_LABELS.get(item.source_type, item.source_type),
        'options': item.options or [],
        'mastery': round(item.mastery, 1),
        'ebbinghaus_stage': item.ebbinghaus_stage,
        'next_review_at': item.next_review_at.strftime('%Y-%m-%d %H:%M'),
        'document_id': item.document_id,
        'document_title': item.document.title if item.document else '',
        'concept_card_id': item.concept_card_id,
        'created_at': item.created_at.strftime('%Y-%m-%d %H:%M'),
        'is_due': item.next_review_at <= timezone.now(),
    }
    if include_back:
        data['back'] = item.back
        data['explanation'] = item.explanation
    return data


def get_wrongbook_overview() -> dict:
    now = timezone.now()
    total = WrongQuestion.objects.count()
    due_count = WrongQuestion.objects.filter(next_review_at__lte=now).count()
    mastered = WrongQuestion.objects.filter(mastery__gte=75).count()
    avg_mastery = 0.0
    if total:
        avg_mastery = round(float(WrongQuestion.objects.aggregate(v=Avg('mastery'))['v'] or 0), 1)
    return {
        'total': total,
        'due_count': due_count,
        'mastered_count': mastered,
        'avg_mastery': avg_mastery,
    }


def list_wrong_questions(limit: int = 100) -> list[dict]:
    qs = WrongQuestion.objects.select_related('document', 'concept_card').order_by('next_review_at', '-created_at')
    return [_wrong_to_dict(item) for item in qs[: max(1, min(limit, 200))]]


def get_due_wrong_questions(limit: int = 20) -> list[dict]:
    now = timezone.now()
    qs = WrongQuestion.objects.filter(next_review_at__lte=now).select_related(
        'document', 'concept_card',
    ).order_by('next_review_at')
    return [_wrong_to_dict(item, include_back=True) for item in qs[: max(1, min(limit, 30))]]


def add_from_memory_card(card_id: int) -> dict:
    card = ConceptCard.objects.select_related('document').filter(id=card_id).first()
    if not card:
        raise ValueError('记忆卡片不存在')
    existing = WrongQuestion.objects.filter(concept_card=card).first()
    if existing:
        return {'created': False, 'item': _wrong_to_dict(existing), 'message': '该卡片已在错题本中'}
    now = timezone.now()
    item = WrongQuestion.objects.create(
        front=card.front,
        back=card.back,
        explanation='',
        question_type='other',
        source_type='memory_card',
        concept_card=card,
        document=card.document,
        next_review_at=now,
    )
    return {'created': True, 'item': _wrong_to_dict(item)}


def add_wrong_question(
    *,
    front: str,
    back: str,
    explanation: str = '',
    question_type: str = 'other',
    options: list | None = None,
    source_type: str = 'generated',
    document_id: int | None = None,
    concept_card_id: int | None = None,
) -> dict:
    front = (front or '').strip()
    back = (back or '').strip()
    if not front or not back:
        raise ValueError('题目与答案不能为空')

    valid_sources = {c[0] for c in WrongQuestion.SOURCE_CHOICES}
    if source_type not in valid_sources:
        source_type = 'generated'

    valid_types = {c[0] for c in WrongQuestion.QUESTION_TYPES}
    if question_type not in valid_types:
        question_type = 'other'

    if concept_card_id:
        return add_from_memory_card(concept_card_id)

    dup = WrongQuestion.objects.filter(front=front, back=back).first()
    if dup:
        return {'created': False, 'item': _wrong_to_dict(dup), 'message': '相同题目已在错题本中'}

    doc = None
    if document_id:
        doc = Document.objects.filter(id=document_id).first()

    now = timezone.now()
    item = WrongQuestion.objects.create(
        front=front,
        back=back,
        explanation=(explanation or '')[:2000],
        question_type=question_type,
        options=options or [],
        source_type=source_type,
        document=doc,
        next_review_at=now,
    )
    return {'created': True, 'item': _wrong_to_dict(item)}


def submit_wrong_review(item_id: int, rating: str) -> dict:
    rating = _normalize_rating(rating)
    if rating not in RATING_CHOICES:
        raise ValueError('无效的评分')
    item = WrongQuestion.objects.filter(id=item_id).first()
    if not item:
        raise ValueError('错题不存在')
    now = timezone.now()
    _schedule_next(item, rating, now)
    item.save()
    return {
        'id': item_id,
        'mastery': round(item.mastery, 1),
        'next_review_at': item.next_review_at.strftime('%Y-%m-%d %H:%M'),
        'ebbinghaus_stage': item.ebbinghaus_stage,
    }


def get_wrong_question_detail(item_id: int) -> dict:
    item = WrongQuestion.objects.select_related('document', 'concept_card').filter(id=item_id).first()
    if not item:
        raise ValueError('错题不存在')
    return _wrong_to_dict(item, include_back=True)


def delete_wrong_question(item_id: int) -> None:
    deleted, _ = WrongQuestion.objects.filter(id=item_id).delete()
    if not deleted:
        raise ValueError('错题不存在')

from functools import lru_cache

from apps.knowledge.models import Category, Document

UNCATEGORIZED_NAME = '未分类'
UNCATEGORIZED_COLOR = '#a8a29e'


def is_system_category(category: Category) -> bool:
    return category.name == UNCATEGORIZED_NAME


def get_uncategorized_category() -> Category:
    cat, _ = Category.objects.get_or_create(
        name=UNCATEGORIZED_NAME,
        defaults={
            'color': UNCATEGORIZED_COLOR,
            'description': '系统默认分类，不可删除',
        },
    )
    if cat.color != UNCATEGORIZED_COLOR:
        cat.color = UNCATEGORIZED_COLOR
        cat.save(update_fields=['color'])
    return cat


def ensure_category_setup() -> None:
    """确保「未分类」存在，并将无分类文档归入其中。"""
    unc = get_uncategorized_category()
    Document.objects.filter(category__isnull=True).update(category=unc)


@lru_cache(maxsize=1)
def _uncategorized_id() -> int:
    return get_uncategorized_category().id


def category_dict(cat: Category, doc_count: int | None = None) -> dict:
    data = {
        'id': cat.id,
        'name': cat.name,
        'color': cat.color,
        'description': cat.description,
        'is_system': is_system_category(cat),
    }
    if doc_count is not None:
        data['doc_count'] = doc_count
    return data


def category_display(doc: Document) -> tuple[str, int, str]:
    if doc.category_id and doc.category:
        return doc.category.name, doc.category.id, doc.category.color
    unc = get_uncategorized_category()
    return unc.name, unc.id, unc.color


def assign_uncategorized_if_needed(doc: Document, save: bool = False) -> Document:
    if not doc.category_id:
        doc.category = get_uncategorized_category()
        if save:
            doc.save(update_fields=['category'])
    return doc

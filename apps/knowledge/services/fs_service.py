from django.db import transaction

from apps.knowledge.models import Document, Folder
from apps.knowledge.services.category_service import category_display, assign_uncategorized_if_needed


def get_or_create_folder_path(path_parts: list[str]) -> Folder | None:
    """按路径片段逐级创建文件夹，如 ['人工智能', '人工智能导论', 'core']"""
    if not path_parts:
        return None
    parent = None
    for name in path_parts:
        folder, _ = Folder.objects.get_or_create(parent=parent, name=name)
        parent = folder
    return parent


def folder_to_dict(folder: Folder, include_children: bool = False) -> dict:
    data = {
        'id': folder.id,
        'name': folder.name,
        'parent_id': folder.parent_id,
        'path': folder.path,
        'updated_at': folder.updated_at.strftime('%Y-%m-%d %H:%M'),
    }
    if include_children:
        data['children'] = [
            folder_to_dict(child, include_children=True)
            for child in folder.children.all().order_by('name')
        ]
        data['documents'] = [
            document_to_dict(doc) for doc in folder.documents.select_related('category').order_by('title')
        ]
    return data


def document_to_dict(doc: Document) -> dict:
    cat_name, cat_id, cat_color = category_display(doc)
    return {
        'id': doc.id,
        'title': doc.title,
        'folder_id': doc.folder_id,
        'file_type': doc.file_type,
        'file_size': doc.file_size,
        'status': doc.status,
        'status_display': doc.get_status_display(),
        'source': doc.source,
        'summary': doc.summary,
        'chunk_count': doc.chunk_count,
        'category': cat_name,
        'category_id': cat_id,
        'category_color': cat_color,
        'tags': list(doc.tags.values_list('name', flat=True)),
        'updated_at': doc.updated_at.strftime('%Y-%m-%d %H:%M'),
        'content_preview': (doc.markdown_content or doc.raw_content or '')[:200],
    }


def build_fs_tree() -> dict:
    doc_qs = Document.objects.select_related('category').order_by('title')
    root_folders = Folder.objects.filter(parent__isnull=True).order_by('name')
    root_docs = doc_qs.filter(folder__isnull=True)
    return {
        'folders': [folder_to_dict(f, include_children=True) for f in root_folders],
        'documents': [document_to_dict(d) for d in root_docs],
    }


def list_folder_contents(folder_id: int | None) -> dict:
    if folder_id:
        folder = Folder.objects.get(id=folder_id)
        return {
            'folder': folder_to_dict(folder),
            'folders': [folder_to_dict(f) for f in folder.children.all().order_by('name')],
            'documents': [document_to_dict(d) for d in folder.documents.all().order_by('title')],
        }
    return {
        'folder': None,
        'folders': [folder_to_dict(f) for f in Folder.objects.filter(parent__isnull=True).order_by('name')],
        'documents': [document_to_dict(d) for d in Document.objects.filter(folder__isnull=True).order_by('title')],
    }


@transaction.atomic
def create_folder(name: str, parent_id: int | None = None) -> Folder:
    name = name.strip()
    if not name:
        raise ValueError('文件夹名称不能为空')
    parent = Folder.objects.filter(id=parent_id).first() if parent_id else None
    if Folder.objects.filter(parent=parent, name=name).exists():
        raise ValueError('同级目录下已存在同名文件夹')
    return Folder.objects.create(name=name, parent=parent)


def rename_folder(folder_id: int, name: str) -> Folder:
    name = name.strip()
    if not name:
        raise ValueError('文件夹名称不能为空')
    folder = Folder.objects.get(id=folder_id)
    if Folder.objects.filter(parent=folder.parent, name=name).exclude(id=folder_id).exists():
        raise ValueError('同级目录下已存在同名文件夹')
    folder.name = name
    folder.save(update_fields=['name', 'updated_at'])
    return folder


def move_folder(folder_id: int, parent_id: int | None) -> Folder:
    folder = Folder.objects.get(id=folder_id)
    if parent_id == folder.id:
        raise ValueError('不能移动到自身')
    parent = Folder.objects.filter(id=parent_id).first() if parent_id else None
    if parent:
        ancestor = parent
        while ancestor:
            if ancestor.id == folder.id:
                raise ValueError('不能移动到子文件夹内')
            ancestor = ancestor.parent
    if Folder.objects.filter(parent=parent, name=folder.name).exclude(id=folder.id).exists():
        raise ValueError('目标目录下已存在同名文件夹')
    folder.parent = parent
    folder.save(update_fields=['parent', 'updated_at'])
    return folder


@transaction.atomic
def delete_folder(folder_id: int) -> None:
    folder = Folder.objects.get(id=folder_id)
    folder.delete()


def rename_document(doc_id: int, title: str) -> Document:
    title = title.strip()
    if not title:
        raise ValueError('文档标题不能为空')
    doc = Document.objects.get(id=doc_id)
    doc.title = title
    doc.save(update_fields=['title', 'updated_at'])
    return doc


def move_document(doc_id: int, folder_id: int | None) -> Document:
    doc = Document.objects.get(id=doc_id)
    folder = Folder.objects.filter(id=folder_id).first() if folder_id else None
    doc.folder = folder
    doc.save(update_fields=['folder', 'updated_at'])
    return doc


def batch_move_items(items: list[dict], target_folder_id: int | None) -> int:
    """批量移动文档/文件夹到目标目录，返回成功数量。"""
    moved = 0
    folder_items = sorted(
        [item for item in items if item.get('type') == 'folder'],
        key=lambda x: x.get('depth', 0),
        reverse=True,
    )
    doc_items = [item for item in items if item.get('type') == 'doc']

    for item in doc_items:
        move_document(item['id'], target_folder_id)
        moved += 1

    for item in folder_items:
        move_folder(item['id'], target_folder_id)
        moved += 1

    return moved

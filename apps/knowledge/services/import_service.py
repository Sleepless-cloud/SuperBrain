import re
from pathlib import Path

from django.conf import settings
from django.db import transaction

from apps.knowledge.models import Document, Folder
from apps.knowledge.services.fs_service import get_or_create_folder_path
from apps.knowledge.services.document_service import process_document


DEFAULT_IMPORT_REL = 'CircuitEval-main/knowledge_base/人工智能/人工智能导论/core'
FOLDER_PATH = ['人工智能', '人工智能导论']
DEFAULT_KB_ROOT_REL = 'CircuitEval-main/knowledge_base'
DEFAULT_IMPORT_DIRS = ['人工智能', '电子信息', '计算机', '数学基础']
# 导入时跳过这些中间层，文档直接落在课程文件夹下
SKIP_IMPORT_SUBFOLDERS = {'core', 'supplementary', 'supplementary2', 'textbook', 'problems'}


def resolve_kb_root(custom_path: str = '') -> Path:
    if custom_path:
        return Path(custom_path)
    env_root = getattr(settings, 'IMPORT_KB_ROOT', '')
    if env_root:
        return Path(env_root)
    docker_root = Path('/import/knowledge_base')
    if docker_root.is_dir():
        return docker_root
    local_root = Path(settings.BASE_DIR).parent / DEFAULT_KB_ROOT_REL
    if local_root.is_dir():
        return local_root
    env_path = getattr(settings, 'IMPORT_KB_PATH', '')
    if env_path:
        p = Path(env_path)
        for candidate in [p, *p.parents]:
            if candidate.name == 'knowledge_base':
                return candidate
            if any((candidate / name).is_dir() for name in DEFAULT_IMPORT_DIRS):
                return candidate
    return local_root


def resolve_import_path(custom_path: str = '') -> Path:
    if custom_path:
        return Path(custom_path)
    env_path = getattr(settings, 'IMPORT_KB_PATH', '')
    if env_path:
        return Path(env_path)
    return Path(settings.BASE_DIR).parent / DEFAULT_IMPORT_REL


def _title_from_filename(filename: str) -> str:
    stem = Path(filename).stem
    stem = re.sub(r'^\d+_', '', stem)
    return stem.replace('_', ' ').replace('-', ' ')


def normalize_import_folder_parts(top_dir: str, rel: Path) -> list[str]:
    """将 source 路径映射为知识库文件夹路径，跳过 core 等中间目录。"""
    parts = list(rel.parent.parts)
    if len(parts) >= 2 and parts[-1] in SKIP_IMPORT_SUBFOLDERS:
        return [top_dir, parts[0]]
    if parts:
        return [top_dir, *parts]
    return [top_dir]


@transaction.atomic
def import_ai_intro_core(source_path: Path | None = None, reindex: bool = False) -> dict:
    """一键导入人工智能导论 core 知识库。"""
    path = source_path or resolve_import_path()
    if not path.exists():
        raise FileNotFoundError(f'导入路径不存在: {path}')

    folder = get_or_create_folder_path(FOLDER_PATH)
    md_files = sorted(path.glob('*.md'))
    if not md_files:
        raise FileNotFoundError(f'目录中未找到 Markdown 文件: {path}')

    created, updated, skipped = 0, 0, 0
    for md_file in md_files:
        content = md_file.read_text(encoding='utf-8', errors='ignore')
        title = _title_from_filename(md_file.name)
        doc = Document.objects.filter(folder=folder, title=title).first()
        if doc and not reindex:
            skipped += 1
            continue
        if doc:
            doc.markdown_content = content
            doc.raw_content = content
            doc.file_type = 'md'
            doc.source = 'import'
            doc.save()
            process_document(doc)
            updated += 1
        else:
            doc = Document.objects.create(
                title=title,
                folder=folder,
                markdown_content=content,
                raw_content=content,
                file_type='md',
                source='import',
            )
            process_document(doc)
            created += 1

    return {
        'path': str(path),
        'folder_id': folder.id if folder else None,
        'folder_path': '/'.join(FOLDER_PATH),
        'total_files': len(md_files),
        'created': created,
        'updated': updated,
        'skipped': skipped,
    }


def _import_md_file(md_file: Path, folder_parts: list[str], reindex: bool) -> str:
    """导入单个 Markdown 文件，返回 created / updated / skipped。"""
    folder = get_or_create_folder_path(folder_parts)
    content = md_file.read_text(encoding='utf-8', errors='ignore')
    title = _title_from_filename(md_file.name)
    doc = Document.objects.filter(folder=folder, title=title).first()
    if doc and not reindex:
        return 'skipped'
    if doc:
        doc.markdown_content = content
        doc.raw_content = content
        doc.file_type = 'md'
        doc.source = 'import'
        doc.save()
        process_document(doc)
        return 'updated'
    doc = Document.objects.create(
        title=title,
        folder=folder,
        markdown_content=content,
        raw_content=content,
        file_type='md',
        source='import',
    )
    process_document(doc)
    return 'created'


def import_knowledge_base(
    source_root: Path | None = None,
    top_dirs: list[str] | None = None,
    reindex: bool = False,
) -> dict:
    """递归导入 knowledge_base 下指定顶级目录的全部 Markdown 知识。"""
    root = source_root or resolve_kb_root()
    dirs = top_dirs or DEFAULT_IMPORT_DIRS
    if not root.exists():
        raise FileNotFoundError(f'知识库根目录不存在: {root}')

    created, updated, skipped = 0, 0, 0
    total_files = 0
    imported_dirs: list[str] = []

    for top_dir in dirs:
        top_path = root / top_dir
        if not top_path.is_dir():
            continue
        imported_dirs.append(top_dir)
        md_files = sorted(top_path.rglob('*.md'))
        for md_file in md_files:
            total_files += 1
            rel = md_file.relative_to(top_path)
            folder_parts = normalize_import_folder_parts(top_dir, rel)
            result = _import_md_file(md_file, folder_parts, reindex)
            if result == 'created':
                created += 1
            elif result == 'updated':
                updated += 1
            else:
                skipped += 1

    if not imported_dirs:
        raise FileNotFoundError(f'未找到可导入目录: {", ".join(dirs)}（根路径: {root}）')

    return {
        'path': str(root),
        'dirs': imported_dirs,
        'total_files': total_files,
        'created': created,
        'updated': updated,
        'skipped': skipped,
    }

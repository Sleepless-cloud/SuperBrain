import re
from pathlib import Path
from typing import Tuple

import markdown
from docx import Document as DocxDocument
from pypdf import PdfReader


SUPPORTED_EXTENSIONS = {'.txt', '.md', '.markdown', '.pdf', '.docx'}


def detect_file_type(filename: str) -> str:
    return Path(filename).suffix.lower().lstrip('.')


def parse_file(file_path: str, file_type: str = '') -> Tuple[str, str]:
    """Parse uploaded file and return (title, content)."""
    path = Path(file_path)
    ext = f'.{file_type}' if file_type and not file_type.startswith('.') else (file_type or path.suffix.lower())
    if not ext.startswith('.'):
        ext = f'.{ext}'

    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(f'不支持的文件类型: {ext}')

    if ext in ('.txt',):
        content = path.read_text(encoding='utf-8', errors='ignore')
    elif ext in ('.md', '.markdown'):
        raw = path.read_text(encoding='utf-8', errors='ignore')
        content = markdown.markdown(raw)
        content = re.sub(r'<[^>]+>', ' ', content)
        content = re.sub(r'\s+', ' ', content).strip()
    elif ext == '.pdf':
        reader = PdfReader(str(path))
        pages = []
        for page in reader.pages:
            text = page.extract_text() or ''
            pages.append(text)
        content = '\n\n'.join(pages)
    elif ext == '.docx':
        doc = DocxDocument(str(path))
        content = '\n'.join(p.text for p in doc.paragraphs if p.text.strip())
    else:
        raise ValueError(f'无法解析: {ext}')

    title = path.stem.replace('_', ' ').replace('-', ' ')
    return title, content.strip()


def chunk_text(text: str, chunk_size: int = 500, overlap: int = 80) -> list[str]:
    """Split text into overlapping chunks by character count."""
    text = re.sub(r'\s+', ' ', text).strip()
    if not text:
        return []

    chunks = []
    start = 0
    length = len(text)
    while start < length:
        end = min(start + chunk_size, length)
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= length:
            break
        start = max(end - overlap, start + 1)
    return chunks

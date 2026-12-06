import logging
import os

from apps.knowledge.models import Document, DocumentChunk
from apps.knowledge.services.organizer import auto_tag_document, build_knowledge_links
from apps.knowledge.services.category_service import assign_uncategorized_if_needed
from apps.knowledge.services.optimizer import invalidate_optimize_cache
from apps.knowledge.services.parser import chunk_text, parse_file

logger = logging.getLogger(__name__)


def process_document(document: Document) -> None:
    """解析、分块并写入数据库。"""
    document.status = 'processing'
    document.save(update_fields=['status'])

    try:
        if document.file:
            file_path = document.file.path
            title, content = parse_file(file_path, document.file_type)
            if not document.title or document.title == os.path.basename(document.file.name):
                document.title = title
        elif document.markdown_content:
            content = document.markdown_content
        else:
            content = document.raw_content

        if not content:
            raise ValueError('文档内容为空')

        document.raw_content = content
        if not document.markdown_content and document.file_type in ('md', 'markdown', 'txt'):
            document.markdown_content = content
        document.summary = content[:300] + ('...' if len(content) > 300 else '')

        chunks = chunk_text(content)
        DocumentChunk.objects.filter(document=document).delete()

        assign_uncategorized_if_needed(document)

        document.tags.clear()
        auto_tag_document(document)

        for idx, chunk_content in enumerate(chunks):
            DocumentChunk.objects.create(
                document=document,
                chunk_index=idx,
                content=chunk_content,
                token_count=len(chunk_content),
            )

        document.chunk_count = len(chunks)
        document.status = 'ready'
        document.parse_error = ''
        document.save()

        invalidate_optimize_cache(document)
        build_knowledge_links(document)

    except Exception as e:
        logger.exception('Document processing failed: %s', document.id)
        document.status = 'failed'
        document.parse_error = str(e)
        document.save(update_fields=['status', 'parse_error'])

"""Load a snapshot into a disposable Django database, never the user's database."""
import os
import platform
import sys
import tempfile
from contextlib import contextmanager
from importlib.metadata import version
from pathlib import Path

from .dataset import digest, read_jsonl


@contextmanager
def isolated_application(dataset):
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
    from django.conf import settings
    if settings.configured:
        raise RuntimeError('Run evaluation in a fresh Python process to isolate the application database')
    with tempfile.TemporaryDirectory(prefix='knowledge-eval-') as directory:
        # Force settings loading, then replace the database before django.setup/AppConfig.ready.
        databases = dict(settings.DATABASES)
        databases['default'] = {**databases['default'], 'NAME': str(Path(directory) / 'evaluation.sqlite3')}
        settings.DATABASES = databases
        import django
        django.setup()
        from django.core.management import call_command
        from django.db import connections
        call_command('migrate', verbosity=0, interactive=False)
        from apps.knowledge.models import Category, Document, DocumentChunk, Tag
        category = Category.objects.create(name='评测课程快照')
        docs = read_jsonl(Path(dataset) / 'corpus.jsonl')
        for doc in docs:
            model = Document.objects.create(id=doc['id'], title=doc['title'], status='ready',
                                            raw_content=doc['raw_content'], markdown_content=doc['markdown_content'],
                                            file_type='md', source='import', category=category,
                                            chunk_count=len(doc['chunks']))
            for tag in doc['tags']:
                obj, _ = Tag.objects.get_or_create(name=tag)
                model.tags.add(obj)
            DocumentChunk.objects.bulk_create([
                DocumentChunk(id=c['id'], document=model, chunk_index=c['chunk_index'],
                              content=c['content'], token_count=len(c['content'])) for c in doc['chunks']
            ])
        try:
            yield docs
        finally:
            connections.close_all()


def environment_metadata():
    root = Path(__file__).resolve().parent.parent
    paths = [*sorted((root / 'evaluation').glob('*.py')),
             root / 'scripts/evaluate.py', root / 'apps/knowledge/services/search.py',
             root / 'apps/knowledge/services/parser.py', root / 'apps/knowledge/services/rag.py',
             root / 'apps/knowledge/services/orchestrator.py']
    return {
        'python': sys.version.split()[0], 'os': platform.system(), 'architecture': platform.machine(),
        'packages': {name: version(name) for name in ('Django', 'langgraph', 'openai')},
        'code_sha256': {str(p.relative_to(root)): digest(p.read_text(encoding='utf-8')) for p in paths},
    }

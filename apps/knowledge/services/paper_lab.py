"""PDF-grounded visual reading. All images and table cells come from the PDF."""
import csv
import io
import re
from pathlib import Path
from threading import RLock

from django.conf import settings
from django.db import transaction

from apps.knowledge.models import DocumentChunk, PaperStudy
from .agent_runtime import current_runtime
from .parser import chunk_text

MAX_PAGES = 60
TEXT_EXTRACTION_VERSION = 2
_pdf_lock = RLock()
CAPTION = re.compile(r'^\s*(?:fig(?:ure)?\.?|table|图|表)\s*[\dIVX]+[.：:\s]', re.I)


def extract_paper(document):
    # pdfplumber renders via PDFium, whose native API is not thread-safe even
    # across different documents. Keep rendering jobs serialized in this process.
    # Model analysis remains parallel after this local tool phase.
    while not _pdf_lock.acquire(timeout=.25):
        runtime = current_runtime()
        if runtime:
            runtime.check()
    try:
        return _extract_paper(document)
    finally:
        _pdf_lock.release()


def _extract_paper(document):
    if not document.file or document.file_type.lower() != 'pdf':
        raise ValueError('论文研读需要上传 PDF 原文件')
    import pdfplumber
    study, _ = PaperStudy.objects.get_or_create(document=document)
    if study.pages and study.extraction.get('text_version') == TEXT_EXTRACTION_VERSION:
        return {'document_id': document.id, 'pages': len(study.pages), 'assets': len(study.assets), **study.extraction}
    target = Path(settings.MEDIA_ROOT) / 'papers' / str(document.id)
    target.mkdir(parents=True, exist_ok=True)
    base_url = f'{settings.MEDIA_URL}papers/{document.id}/'
    pages, assets, warnings = [], [], []
    with pdfplumber.open(document.file.path) as pdf:
        total = len(pdf.pages)
        if total > MAX_PAGES:
            warnings.append(f'PDF 共 {total} 页，本轮分析前 {MAX_PAGES} 页；后续页面未纳入结论。')
        for number, page in enumerate(pdf.pages[:MAX_PAGES], 1):
            runtime = current_runtime()
            if runtime:
                runtime.check()
            # Font-relative spacing avoids joining words in small-font papers.
            # PDF content flow also preserves column order in common research PDFs.
            text = page.extract_text(layout=False, x_tolerance_ratio=.15, use_text_flow=True) or ''
            page_file = f'page-{number}.png'
            rendered = page.to_image(resolution=110, antialias=True)
            rendered.save(str(target / page_file), format='PNG')
            pages.append({'number': number, 'text': text, 'image': base_url + page_file,
                          'url': document.file.url + f'#page={number}'})
            # Crops are candidates anchored to captions. Full-page source is always available.
            lines = page.extract_text_lines(x_tolerance_ratio=.15) or []
            captions = [line for line in lines if CAPTION.match(line.get('text', ''))]
            graphics = list(page.images) + [r for r in page.rects if r['width'] > 30 and r['height'] > 20]
            graphics += [c for c in page.curves if c.get('width', 0) > 20 and c.get('height', 0) > 20]
            for i, caption in enumerate(captions[:6]):
                if len(assets) >= 50:
                    break
                is_table = bool(re.match(r'^\s*(?:table|表)', caption['text'], re.I))
                x0 = max(0, float(caption['x0']) - 6)
                x1 = min(float(page.width), max(float(caption['x1']) + 6, x0 + 220))
                top = max(0, float(caption['top']) - 260)
                bottom = min(float(page.height), float(caption['bottom']) + 12)
                nearby = [g for g in graphics if g['bottom'] <= caption['top'] + 12 and
                          g['bottom'] >= caption['top'] - 240 and g['top'] >= caption['top'] - 380]
                if nearby and not is_table:
                    x0 = max(0, min(g['x0'] for g in nearby) - 6)
                    x1 = min(page.width, max(g['x1'] for g in nearby) + 6)
                    top = max(0, min(g['top'] for g in nearby) - 6)
                    bottom = min(page.height, caption['bottom'] + 12)
                elif is_table:
                    top = max(0, caption['top'] - 8)
                    bottom = min(page.height, caption['bottom'] + 240)
                bbox = (x0, top, x1, bottom)
                if x1 <= x0 or bottom <= top:
                    continue
                name = f'figure-{number}-{i}.png'
                try:
                    page.crop(bbox).to_image(resolution=125, antialias=True).save(str(target / name), format='PNG')
                    assets.append({'id': f'figure-{number}-{i}', 'type': 'table_region' if is_table else 'figure',
                                   'caption': caption['text'], 'page': number, 'image': base_url + name,
                                   'page_image': base_url + page_file, 'url': pages[-1]['url'],
                                   'extraction': 'caption_candidate', 'bbox': list(bbox)})
                except (ValueError, RuntimeError):
                    warnings.append(f'第 {number} 页的图表区域无法裁剪，可查看整页原文。')
            # Deterministic ruled-table extraction; never invent a numeric cell using an LLM.
            try:
                tables = page.find_tables()
                for i, table in enumerate(tables[:4]):
                    rows = [[str(cell or '').strip() for cell in row] for row in table.extract()]
                    if len(rows) < 2 or max((len(r) for r in rows), default=0) < 2:
                        continue
                    name = f'table-{number}-{i}.png'
                    page.crop(table.bbox).to_image(resolution=125, antialias=True).save(str(target / name), format='PNG')
                    assets.append({'id': f'table-{number}-{i}', 'type': 'table', 'caption': f'表格 · 第 {number} 页',
                                   'page': number, 'image': base_url + name, 'rows': rows[:60],
                                   'page_image': base_url + page_file, 'url': pages[-1]['url'],
                                   'extraction': 'pdf_cells', 'bbox': list(table.bbox)})
            except (ValueError, RuntimeError):
                warnings.append(f'第 {number} 页的表格结构提取失败，请以整页图片核对数据。')
            page.close()
    text_pages = sum(len(p['text'].strip()) >= 40 for p in pages)
    if not text_pages:
        warnings.append('未提取到可用文本，可能是扫描 PDF；已保留页面图片，需要可复制文字的 PDF 才能生成有依据的研读。')
    extraction = {'total_pages': total, 'analyzed_pages': len(pages), 'text_pages': text_pages,
                  'warnings': warnings, 'ocr': False, 'figure_method': 'caption_anchored_candidate',
                  'tables_method': 'pdf_vector_lines', 'text_version': TEXT_EXTRACTION_VERSION}
    with transaction.atomic():
        study.pages, study.assets, study.extraction = pages, assets, extraction
        study.save()
        document.raw_content = '\n\n'.join(p['text'] for p in pages)
        document.summary = document.raw_content[:300]
        chunks = []
        for page in pages:
            for content in chunk_text(page['text']):
                chunks.append(DocumentChunk(document=document, chunk_index=len(chunks), content=content,
                                            token_count=len(content) // 2, page_start=page['number'], page_end=page['number']))
        DocumentChunk.objects.filter(document=document).delete()
        DocumentChunk.objects.bulk_create(chunks)
        document.chunk_count = len(chunks)
        document.status = 'ready' if text_pages else 'failed'
        document.parse_error = '' if text_pages else '扫描 PDF 尚未接入 OCR，请上传可复制文本的 PDF'
        document.save(update_fields=['raw_content', 'summary', 'chunk_count', 'status', 'parse_error'])
    return {'document_id': document.id, 'pages': len(pages), 'assets': len(assets), **extraction}


def paper_data(study, *, detail=False):
    data = {'id': study.id, 'document_id': study.document_id, 'title': study.document.title,
            'pdf_url': study.document.file.url if study.document.file else '',
            'page_count': len(study.pages), 'asset_count': len(study.assets),
            'ready': bool(study.dossier), 'extraction': study.extraction,
            'created_at': study.created_at.isoformat()}
    if detail:
        data.update(pages=[{k: v for k, v in p.items() if k != 'text'} for p in study.pages],
                    assets=study.assets, dossier=study.dossier)
    return data


def table_csv(asset):
    out = io.StringIO()
    writer = csv.writer(out)
    # Spreadsheet formula injection protection; source is still visible as PDF.
    writer.writerows([['\'' + cell if cell.lstrip().startswith(('=', '+', '-', '@')) else cell for cell in row]
                      for row in asset.get('rows', [])])
    return '\ufeff' + out.getvalue()

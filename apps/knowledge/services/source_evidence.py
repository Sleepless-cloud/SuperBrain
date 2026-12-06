"""Deterministic citation passages: the model selects IDs; code copies the source."""
import re
import unicodedata

CONTRACT_VERSION = 2
SOURCE_VERSION = 2
_HEADING = re.compile(r'^(?:\d{1,2}(?:\.\d{1,2})*\.?|[A-Z](?:\.\d{1,2})*\.?)\s+([A-Z][^\n]{1,90})$')


def sectioned_pages(pages):
    """Carry explicit PDF section headings across pages, retaining original text."""
    heading = 'Abstract'
    for page in pages:
        pieces, start, position = [], 0, 0
        for line in page['text'].splitlines(keepends=True):
            text = line.strip()
            match = _HEADING.match(text)
            unnumbered = text.lower() in ('abstract', 'references', 'bibliography', 'related work',
                                         'acknowledgments', 'acknowledgements', 'appendix')
            if match or unnumbered:
                if position > start:
                    pieces.append((heading, page['text'][start:position]))
                heading = match.group(1) if match else text
                start = position
            position += len(line)
        if start < len(page['text']):
            pieces.append((heading, page['text'][start:]))
        yield page, pieces


def section_scope(heading):
    key = normal(heading)
    if any(word in key for word in ('relatedwork', 'priorwork', 'background')):
        return 'prior_work'
    if key in ('references', 'bibliography'):
        return 'bibliography'
    return 'main'


def normal(text):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', str(text))).lower()


def evidence_catalog(sources):
    catalog, model_sources = {}, []
    for source in sources:
        text, start, passages = source['text'], 0, []
        while start < len(text):
            end = min(start + 520, len(text))
            if end < len(text):
                boundaries = list(re.finditer(r'[.!?。！？](?:\s|$)|\n', text[start:end]))
                if boundaries and boundaries[-1].end() >= 260:
                    end = start + boundaries[-1].end()
                else:
                    space = text.rfind(' ', start + 260, end)
                    if space > start:
                        end = space
            quote = text[start:end].strip()
            if len(normal(quote)) >= 8:
                evidence_id = f'{source["id"]}:E{len(passages) + 1}'
                catalog[evidence_id] = {'source': source, 'quote': quote}
                passages.append({'evidence_id': evidence_id, 'text': quote})
            if end >= len(text):
                break
            # Overlap preserves a sentence that straddles two passages.
            start = max(start + 1, end - 80)
        model_sources.append({**{k: source.get(k) for k in ('id', 'title', 'document_id', 'page', 'section', 'scope')},
                              'passages': passages})
    return catalog, model_sources


def resolve_citation(item, sources_by_id, catalog):
    """Accept a known passage ID or a legacy quote verified against its exact source."""
    evidence_id = item.get('evidence_id')
    if evidence_id:
        entry = catalog.get(evidence_id) if isinstance(evidence_id, str) else None
        if not entry:
            return None, '', 'unknown_evidence_id'
        return entry['source'], entry['quote'], None
    source_id = item.get('source_id')
    source = sources_by_id.get(source_id) if isinstance(source_id, str) else None
    if not source:
        return None, '', 'unknown_source_id'
    quote = item.get('quote', '')
    if not isinstance(quote, str) or len(normal(quote)) < 8:
        return None, '', 'missing_quote'
    if len(quote) > 800 or normal(quote) not in normal(source['text']):
        return None, '', 'quote_not_in_source'
    return source, quote, None

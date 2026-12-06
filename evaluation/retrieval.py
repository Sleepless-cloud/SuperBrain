"""Production-parity lexical baseline and predeclared component ablations."""
import math
import random
import re
import statistics
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter

from .dataset import dataset_hashes, read_jsonl, validate_dataset, write_json, write_jsonl
from .environment import environment_metadata, isolated_application
from .metrics import paired_document_bootstrap, percentile, score_retrieval, summarize


@dataclass(frozen=True)
class Variant:
    name: str
    title_boost: float = 3
    tag_boost: float = 2
    coverage_weight: bool = True
    chinese_bigrams: bool = True
    chunk_size: int = 500
    overlap: int = 80
    original_chunks: bool = True


# Declared before observing results. Chunk studies are parameter studies, not single-component removals.
VARIANTS = [
    Variant('baseline'), Variant('no_title', title_boost=0), Variant('no_tags', tag_boost=0),
    Variant('no_coverage', coverage_weight=False), Variant('no_bigrams', chinese_bigrams=False),
    Variant('no_overlap', overlap=0, original_chunks=False),
    Variant('chunks_250', chunk_size=250, overlap=40, original_chunks=False),
    Variant('chunks_1000', chunk_size=1000, overlap=160, original_chunks=False),
]


class SnapshotRetriever:
    """Uses exactly the production BM25-like formula; parity is checked against the ORM service."""
    def __init__(self, docs, variant):
        self.variant = variant
        self.chunks = []
        from apps.knowledge.services.parser import chunk_text
        for doc in docs:
            if variant.original_chunks:
                chunks = doc['chunks']
            else:
                chunks, cursor = [], 0
                for index, content in enumerate(chunk_text(doc['text'], variant.chunk_size, variant.overlap)):
                    start = doc['text'].find(content, cursor)
                    if start < 0:
                        raise ValueError('Rechunked text is missing from source')
                    chunks.append({'id': doc['id'] * 10000 + index, 'chunk_index': index,
                                   'content': content, 'start': start, 'end': start + len(content)})
                    cursor = start + 1
            for chunk in chunks:
                self.chunks.append({**chunk, 'chunk_id': chunk['id'], 'document_id': doc['id'],
                                    'title': doc['title'], 'tags': doc['tags']})

    def search(self, query, top_k=30, document_ids=None):
        from apps.knowledge.services.search import _STOP_TERMS, query_terms
        if self.variant.chinese_bigrams:
            terms = query_terms(query)
        else:
            terms = list(dict.fromkeys(t for t in re.findall(r'[a-zA-Z0-9_]+|[\u4e00-\u9fff]+', query.lower()[:1000])
                                       if t not in _STOP_TERMS))[:64]
        chunks = self.chunks if document_ids is None else [c for c in self.chunks if c['document_id'] in document_ids]
        if not chunks or not terms:
            return []
        avg_length = sum(max(1, len(c['content'])) for c in chunks) / len(chunks)
        frequencies = []
        for chunk in chunks:
            body, title = chunk['content'].lower(), chunk['title'].lower()
            tags = ' '.join(chunk['tags']).lower()
            frequencies.append({term: body.count(term) + self.variant.title_boost * title.count(term)
                                + self.variant.tag_boost * tags.count(term) for term in terms})
        df = Counter(term for freq in frequencies for term, count in freq.items() if count)
        hits = []
        for chunk, freq in zip(chunks, frequencies):
            score = 0.0
            for term, tf in freq.items():
                if tf:
                    idf = math.log(1 + (len(chunks) - df[term] + 0.5) / (df[term] + 0.5))
                    score += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * len(chunk['content']) / avg_length))
            coverage = sum(bool(tf) for tf in freq.values()) / len(terms)
            if self.variant.coverage_weight:
                score *= coverage
            if score > 0:
                hits.append({**chunk, 'score': score, 'query_coverage': round(coverage, 4)})
        hits.sort(key=lambda h: (-h['score'], h['document_id'], h['chunk_id']))
        return hits[:top_k]


def run_retrieval(dataset, output, repeats=3):
    if not 1 <= repeats <= 20:
        raise ValueError('repeats must be between 1 and 20')
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    validation = validate_dataset(dataset)
    cases = read_jsonl(Path(dataset) / 'rag.jsonl')
    rows, parity_times = [], []
    with isolated_application(dataset) as docs:
        from apps.knowledge.services.search import SearchService
        baseline = SnapshotRetriever(docs, VARIANTS[0])
        # Check all query results, not only a favorable sample. ORM latency is reported separately.
        for case in cases:
            scope = case['document_ids'] or None
            expected = baseline.search(case['query'], document_ids=scope)
            started = perf_counter()
            actual = SearchService().search(case['query'], top_k=30, document_ids=scope)
            parity_times.append((perf_counter() - started) * 1000)
            if ([h['chunk_id'] for h in actual] != [h['chunk_id'] for h in expected]
                    or any(not math.isclose(a['score'], b['score'], rel_tol=1e-10) for a, b in zip(actual, expected))):
                raise AssertionError('Production baseline parity failed: ' + case['id'])
        print(f'Production parity: {len(cases)} queries matched', flush=True)
        retrievers = {v.name: SnapshotRetriever(docs, v) for v in VARIANTS}
        indexed_rows = {}
        # Interleave variants and shuffle order per repetition to reduce order/warmup bias.
        for repeat in range(repeats):
            jobs = [(case, variant) for case in cases for variant in VARIANTS]
            random.Random(20261020 + repeat).shuffle(jobs)
            for case, variant in jobs:
                started = perf_counter()
                hits = retrievers[variant.name].search(case['query'], document_ids=case['document_ids'] or None)
                elapsed = (perf_counter() - started) * 1000
                key = (variant.name, case['id'])
                if key not in indexed_rows:
                    indexed_rows[key] = {
                        'variant': variant.name, 'case_id': case['id'], 'split': case['split'],
                        'category': case['category'], 'group_id': case['group_id'],
                        'answerable': case['answerable'], 'scores': score_retrieval(case, hits),
                        'latency_samples_ms': [], 'hits': [
                            {k: h[k] for k in ('document_id', 'chunk_id', 'start', 'end', 'score')} for h in hits],
                    }
                indexed_rows[key]['latency_samples_ms'].append(elapsed)
            print(f'Retrieval repetition {repeat + 1}/{repeats} complete', flush=True)
        for row in indexed_rows.values():
            row['latency_ms'] = statistics.median(row['latency_samples_ms'])
            rows.append(row)
        rows.sort(key=lambda r: (r['variant'], r['case_id']))
        summary = {}
        for variant in VARIANTS:
            selected = [r for r in rows if r['variant'] == variant.name]
            summary[variant.name] = {
                'configuration': asdict(variant), 'indexed_chunks': len(retrievers[variant.name].chunks),
                'splits': {split: summarize([r for r in selected if r['split'] == split]) for split in ('dev', 'test')},
                'test_categories': {category: summarize([r for r in selected if r['split'] == 'test' and r['category'] == category])
                                    for category in sorted({c['category'] for c in cases})},
                'test_single_document_paired_delta': paired_document_bootstrap(
                    [r for r in rows if r['variant'] == 'baseline' and r['split'] == 'test'],
                    [r for r in selected if r['split'] == 'test'], 'evidence_recall_at_5'),
            }
        artifact = {'status': 'completed', 'created_at': datetime.now(timezone.utc).isoformat(),
                    'dataset_validation': validation, 'dataset_hashes': dataset_hashes(dataset),
                    'timing_repeats': repeats, 'variants': summary,
                    'production_parity': {'queries': len(cases), 'matched': len(cases),
                                          'latency_p50_ms': statistics.median(parity_times),
                                          'latency_p95_ms': percentile(parity_times, 0.95)},
                    'environment': environment_metadata(), 'live_model_calls': 0}
    write_jsonl(output / 'retrieval_rows.jsonl', rows)
    write_json(output / 'retrieval_summary.json', artifact)
    by_case = {c['id']: c for c in cases}
    failures = []
    for row in rows:
        if row['split'] == 'test' and row['answerable'] and row['scores']['all_evidence_at_5'] == 0:
            case = by_case[row['case_id']]
            failures.append({**row, 'query': case['query'], 'gold_evidence': case['evidence']})
    write_jsonl(output / 'retrieval_failures.jsonl', failures)
    return {'status': 'completed', 'variants': len(VARIANTS), 'cases': len(cases),
            'raw_rows': len(rows), 'parity_queries': len(cases), 'output': str(output)}

"""Evidence-span metrics stay comparable when chunk boundaries change."""
import random
import statistics


def mean(values):
    values = [v for v in values if v is not None]
    return statistics.mean(values) if values else None


def percentile(values, fraction):
    if not values:
        return None
    ordered = sorted(values)
    pos = (len(ordered) - 1) * fraction
    lower = int(pos)
    return ordered[lower] + (ordered[min(lower + 1, len(ordered) - 1)] - ordered[lower]) * (pos - lower)


def span_coverage(evidence, hits):
    intervals = sorted((max(evidence['start'], h['start']), min(evidence['end'], h['end']))
                       for h in hits if h['document_id'] == evidence['document_id']
                       and h['end'] > evidence['start'] and h['start'] < evidence['end'])
    covered, end = 0, evidence['start']
    for left, right in intervals:
        covered += max(0, right - max(left, end))
        end = max(end, right)
    return covered / (evidence['end'] - evidence['start'])


def evidence_recall(evidence, hits):
    if not evidence:
        return None
    return sum(span_coverage(e, hits) >= 0.9 for e in evidence) / len(evidence)


def score_retrieval(case, hits):
    gold = case['evidence']
    scores = {}
    for k in (1, 5, 10):
        recall = evidence_recall(gold, hits[:k])
        scores[f'evidence_recall_at_{k}'] = recall
        scores[f'all_evidence_at_{k}'] = float(recall == 1) if gold else None
        documents = {e['document_id'] for e in gold}
        scores[f'document_recall_at_{k}'] = len(documents & {h['document_id'] for h in hits[:k]}) / len(documents) if documents else None
    ranks = [rank for rank in range(1, min(10, len(hits)) + 1)
             if evidence_recall(gold, hits[:rank]) not in (None, 0)]
    scores['mrr_at_10'] = 1 / ranks[0] if ranks else (0.0 if gold else None)
    packed, characters = [], 0
    for hit in hits:
        if characters + len(hit['content']) <= 2500:
            packed.append(hit)
            characters += len(hit['content'])
    scores['evidence_recall_at_2500_chars'] = evidence_recall(gold, packed)
    scores['top5_characters'] = sum(len(h['content']) for h in hits[:5])
    scores['retrieval_empty'] = not hits
    # Empty retrieval on negative cases is not a measured model refusal.
    return scores


def summarize(rows):
    keys = sorted({key for row in rows for key in row['scores']})
    return {'cases': len(rows), 'answerable_cases': sum(r['answerable'] for r in rows),
            **{key: mean([r['scores'].get(key) for r in rows]) for key in keys},
            'latency_p50_ms': percentile([r['latency_ms'] for r in rows], 0.5),
            'latency_p95_ms': percentile([r['latency_ms'] for r in rows], 0.95),
            'negative_empty_retrieval_rate': mean([float(r['scores']['retrieval_empty']) for r in rows if not r['answerable']])}


def paired_document_bootstrap(baseline, alternative, key, draws=1000, seed=20261020):
    """Only single-document cases; multi-document evidence shares secondary documents."""
    base = {r['case_id']: r for r in baseline if r['category'] in ('literal', 'paraphrase')}
    groups = {}
    for row in alternative:
        original = base.get(row['case_id'])
        if original and row['scores'].get(key) is not None:
            groups.setdefault(row['group_id'], []).append(row['scores'][key] - original['scores'][key])
    differences = [mean(values) for values in groups.values()]
    if not differences:
        return None
    rng = random.Random(seed)
    sampled = [mean(rng.choices(differences, k=len(differences))) for _ in range(draws)]
    return {'delta': mean(differences), 'lower_95': percentile(sampled, 0.025),
            'upper_95': percentile(sampled, 0.975), 'document_clusters': len(differences),
            'draws': draws, 'seed': seed, 'population': 'literal+paraphrase only'}

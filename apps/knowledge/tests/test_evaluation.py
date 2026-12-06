from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase

from apps.knowledge.models import Document, DocumentChunk
from apps.knowledge.services.rag import INSUFFICIENT, RAGOptions, run_rag
from apps.knowledge.services.search import SearchService
from evaluation.dataset import read_jsonl, validate_dataset
from evaluation.live import score_plan, select_stratified, summarize_generations
from evaluation.metrics import evidence_recall, paired_document_bootstrap, score_retrieval, span_coverage
from evaluation.retrieval import SnapshotRetriever, Variant

DATASET = Path(__file__).resolve().parents[3] / 'evaluation/datasets/course_v1'


class MetricTests(SimpleTestCase):
    def test_overlap_is_counted_once_and_boundary_coverage_is_explicit(self):
        evidence = {'document_id': 1, 'start': 10, 'end': 30}
        hits = [{'document_id': 1, 'start': 10, 'end': 22},
                {'document_id': 1, 'start': 18, 'end': 28},
                {'document_id': 2, 'start': 0, 'end': 100}]
        self.assertEqual(span_coverage(evidence, hits), 0.9)
        self.assertEqual(evidence_recall([evidence], hits), 1)
        self.assertEqual(evidence_recall([evidence], hits[:1]), 0)

    def test_no_gold_evidence_is_missing_not_zero_or_perfect(self):
        result = score_retrieval({'evidence': []}, [])
        self.assertIsNone(result['evidence_recall_at_5'])
        self.assertIsNone(result['mrr_at_10'])
        self.assertTrue(result['retrieval_empty'])

    def test_multi_document_complete_evidence_requires_both_sources(self):
        evidence = [{'document_id': i, 'start': 0, 'end': 20} for i in (1, 2)]
        hits = [{'document_id': 1, 'start': 0, 'end': 20, 'content': 'x' * 20}]
        score = score_retrieval({'evidence': evidence}, hits)
        self.assertEqual(score['evidence_recall_at_5'], 0.5)
        self.assertEqual(score['all_evidence_at_5'], 0)
        self.assertEqual(score['document_recall_at_5'], 0.5)

    def test_paired_bootstrap_is_reproducible_and_excludes_shared_multi_document_cases(self):
        baseline = [{'case_id': str(i), 'group_id': str(i // 2), 'category': 'literal',
                     'scores': {'r': 0.0}} for i in range(4)]
        variant = [{**r, 'scores': {'r': 1.0}} for r in baseline]
        baseline.append({'case_id': 'multi', 'category': 'multi_document'})
        self.assertEqual(paired_document_bootstrap(baseline, variant, 'r'),
                         paired_document_bootstrap(baseline, variant, 'r'))
        result = paired_document_bootstrap(baseline, variant, 'r')
        self.assertEqual(result['document_clusters'], 2)
        self.assertEqual(result['lower_95'], 1)

    def test_plan_matching_accepts_independent_order_but_checks_parameters_and_dependencies(self):
        expected = [{'task': 'summary', 'options': {}, 'depends_on_tasks': []},
                    {'task': 'question', 'options': {'question_count': 3}, 'depends_on_tasks': []}]
        plan = [{'id': 'q', 'task': 'question', 'options': {'question_count': 3}, 'depends_on': []},
                {'id': 's', 'task': 'summary', 'options': {}, 'depends_on': []}]
        self.assertTrue(score_plan(expected, plan)['exact_workflow_match'])
        plan[0]['options']['question_count'] = 2
        self.assertFalse(score_plan(expected, plan)['required_parameters_correct'])
        plan[0]['options']['question_count'] = 3
        plan[1]['depends_on'] = ['q']
        self.assertFalse(score_plan(expected, plan)['dependencies_correct'])

    def test_snapshot_checksums_spans_split_and_authorship_are_valid(self):
        result = validate_dataset(DATASET)
        self.assertEqual(result['rag_cases'], 300)
        self.assertEqual(result['agent_cases'], 100)
        self.assertEqual(result['human_reviewed'], 0)
        self.assertEqual(result['unique_evidence_spans'], 88)
        selected = select_stratified(read_jsonl(DATASET / 'rag.jsonl'), 24)
        self.assertEqual(len(selected), 24)
        self.assertEqual({c['split'] for c in selected}, {'test'})
        self.assertEqual(len({c['category'] for c in selected}), 5)

    def test_unavailable_judge_does_not_become_zero_accuracy(self):
        rows = [{'judge': None, 'answerable': True, 'status': 'error',
                 'metrics': {'elapsed_ms': 1, 'llm_calls': 0, 'prompt_tokens': 0, 'completion_tokens': 0}}]
        summary = summarize_generations(rows)
        self.assertEqual(summary['judge_coverage'], 0)
        self.assertIsNone(summary['judged_answerable_correct_rate'])


class EvaluationIntegrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.text = '哈希碰撞是不同输入得到相同哈希值的情况。链地址法可处理碰撞。'
        cls.doc = Document.objects.create(title='哈希碰撞', status='ready', raw_content=cls.text)
        cls.chunk = DocumentChunk.objects.create(document=cls.doc, content=cls.text)

    def run_graph(self, **kwargs):
        return run_rag('哈希碰撞是什么', [self.doc.id], '课程助手', '回答问题', **kwargs)

    @patch('apps.knowledge.services.rag.call_llm_required')
    def test_no_verification_ablation_never_claims_grounded_or_crashes_on_invalid_source(self, llm):
        llm.return_value = '答案引用了不存在的来源。[S99]'
        result = self.run_graph(options=RAGOptions(enable_verification=False))
        self.assertEqual(llm.call_count, 1)
        self.assertEqual(result['metadata']['status'], 'unverified')
        self.assertEqual(result['metadata']['verification'], 'disabled')
        self.assertEqual(result['citations'], [])
        self.assertIn('[S99]', result['content'])

    @patch('apps.knowledge.services.rag.llm_available', return_value=True)
    @patch('apps.knowledge.services.rag.call_llm_required')
    def test_no_rewrite_ablation_makes_no_model_call_on_empty_retrieval(self, llm, available):
        result = run_rag('xyzzy absent', [self.doc.id], '助手', '回答', options=RAGOptions(enable_rewrite=False))
        self.assertEqual(result['content'], INSUFFICIENT)
        self.assertEqual(result['metadata']['retrieval_attempts'], 1)
        llm.assert_not_called()

    @patch('apps.knowledge.services.rag.call_llm_required')
    def test_no_repair_ablation_stops_after_one_failed_verification(self, llm):
        llm.side_effect = ['错误结论。[S1]', '{"supported": false, "issues": ["无依据"]}']
        result = self.run_graph(options=RAGOptions(max_generation_attempts=1, generation_max_tokens=384), include_sources=True)
        self.assertEqual(result['metadata']['generation_attempts'], 1)
        self.assertEqual(result['content'], INSUFFICIENT)
        self.assertEqual(llm.call_count, 2)
        self.assertEqual(llm.call_args_list[0].kwargs['max_tokens'], 384)
        self.assertEqual(len(result['retrieved_sources']), 1)

    def test_snapshot_scorer_matches_production_and_preserves_empty_scope(self):
        docs = [{'id': self.doc.id, 'title': self.doc.title, 'text': self.text, 'tags': [],
                 'chunks': [{'id': self.chunk.id, 'chunk_index': 0, 'content': self.text,
                             'start': 0, 'end': len(self.text)}]}]
        scorer = SnapshotRetriever(docs, Variant('baseline'))
        for query in ('哈希碰撞', '链地址法', 'absent'):
            expected = SearchService().search(query)
            actual = scorer.search(query)
            self.assertEqual([h['chunk_id'] for h in actual], [h['chunk_id'] for h in expected])
            if actual:
                self.assertAlmostEqual(actual[0]['score'], expected[0]['score'])
        self.assertEqual(scorer.search('哈希碰撞', document_ids=[]), [])

    def test_experiment_options_keep_attempts_bounded(self):
        for attempts in (0, 3, True):
            with self.assertRaises(ValueError):
                RAGOptions(max_generation_attempts=attempts)

    def test_all_expected_agent_plans_are_accepted_by_the_real_plan_validator(self):
        from apps.knowledge.services.orchestrator import _validate_plan
        for case in read_jsonl(DATASET / 'agent.jsonl'):
            with self.subTest(case=case['id']):
                ids = {s['task']: 's' + str(i) for i, s in enumerate(case['expected_steps'])}
                raw = {'steps': [{'id': ids[s['task']], 'task': s['task'], 'prompt': case['prompt'],
                                  'depends_on': [ids[d] for d in s['depends_on_tasks']], **s['options']}
                                 for s in case['expected_steps']]}
                request = {'prompt': case['prompt'], 'document_ids': case['document_ids'],
                           'options': {'question_type': 'choice', 'question_count': 1, 'style': 'blog'}}
                result = _validate_plan(raw, request, 4)
                self.assertTrue(score_plan(case['expected_steps'], result)['exact_workflow_match'])

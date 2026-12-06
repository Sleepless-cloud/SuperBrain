import json
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from django.test import TestCase, override_settings
from openai import APITimeoutError

from apps.knowledge.models import AgentRun, Document, DocumentChunk, GeneratedContent
from apps.knowledge.services.agent_runtime import AgentRuntime, BudgetExceeded, current_runtime, runtime_scope

PASS = '{"supported": true, "issues": []}'
ANSWER = '哈希碰撞指不同输入得到相同哈希值。[S1]'
PROVIDERS = {'default_provider': 'test', 'test': {
    'api_key': 'test-only', 'model': 'test-model', 'api_base': 'https://example.invalid/v1',
}}


@override_settings(LLM_PROVIDERS=PROVIDERS)
class OrchestratorTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.doc = Document.objects.create(title='哈希笔记', status='ready',
                                          raw_content='哈希碰撞指不同输入得到相同哈希值。')
        DocumentChunk.objects.create(document=cls.doc, content=cls.doc.raw_content)

    def setUp(self):
        mock = patch('openai.OpenAI')
        self.client_factory = mock.start()
        self.addCleanup(mock.stop)
        self.create = self.client_factory.return_value.chat.completions.create

    @staticmethod
    def response(text):
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))],
                               usage=SimpleNamespace(prompt_tokens=20, completion_tokens=5))

    def responses(self, texts):
        self.create.side_effect = [self.response(t) if isinstance(t, str) else t for t in texts]

    def post(self, data, url='/api/agent/run/'):
        return self.client.post(url, json.dumps(data), content_type='application/json')

    def explicit(self, **extra):
        return self.post({'type': 'qa', 'prompt': '哈希碰撞是什么', 'document_ids': [self.doc.id], **extra})

    def test_explicit_dispatch_has_no_planner_call_and_preserves_legacy_shape(self):
        self.responses([ANSWER, PASS])
        response = self.post({'type': 'qa', 'prompt': '哈希碰撞是什么',
                              'document_ids': [self.doc.id]}, '/api/generate/')
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        run = payload['orchestration']
        self.assertEqual(run['status'], 'completed')
        self.assertEqual(run['metrics']['llm_calls'], 2)
        self.assertEqual(run['metrics']['prompt_tokens'], 40)
        self.assertEqual(run['metrics']['completion_tokens'], 10)
        self.assertTrue(run['metrics']['usage_complete'])
        self.assertEqual(payload['content']['rag']['orchestrator_run_id'], run['run_id'])
        self.assertIn('<a href="/documents/?', payload['content']['content_html'])
        saved = GeneratedContent.objects.get()
        self.assertEqual(saved.rag_metadata['orchestrator_step_id'], 'step1')
        detail = self.client.get('/api/agent/runs/' + run['run_id'] + '/').json()['orchestration']
        self.assertEqual(detail['status'], 'completed')
        self.assertEqual([c['stage'] for c in detail['trace']['model_calls']], ['rag.generate', 'rag.verify'])
        self.assertIsNone(current_runtime())

    def test_auto_plan_executes_dependencies_and_passes_options(self):
        plan = {'steps': [
            {'id': 'overview', 'task': 'summary', 'prompt': '哈希碰撞'},
            {'id': 'quiz', 'task': 'question', 'prompt': '哈希碰撞', 'depends_on': ['overview'],
             'question_count': 2, 'question_type': 'judge'},
        ]}
        self.responses([json.dumps(plan), ANSWER, PASS, ANSWER, PASS])
        response = self.post({'prompt': '总结哈希碰撞，再根据总结出两道判断题', 'document_ids': [self.doc.id]})
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(len(payload['contents']), 2)
        self.assertEqual(payload['orchestration']['status'], 'completed')
        self.assertEqual(payload['content']['question_type'], 'judge')
        quiz_prompt = self.create.call_args_list[3].kwargs['messages'][1]['content']
        self.assertIn('前置任务结果', quiz_prompt)
        self.assertIn('2 道判断题', quiz_prompt)
        self.assertEqual(self.create.call_count, 5)

    def test_invalid_plan_is_rejected_before_any_worker_runs(self):
        invalid = [
            'not json',
            json.dumps({'steps': []}),
            json.dumps({'steps': [{'id': 'x', 'task': 'shell'}]}),
            json.dumps({'steps': [{'id': 'x', 'task': 'qa', 'document_ids': [999]}]}),
            json.dumps({'steps': [{'id': 'x', 'task': 'qa', 'depends_on': ['x']}]}),
            json.dumps({'steps': [{'id': 'x', 'task': 'qa', 'depends_on': ['y']},
                                  {'id': 'y', 'task': 'qa'}]}),
            json.dumps({'steps': [{'id': 'x', 'task': 'qa'}, {'id': 'x', 'task': 'qa'}]}),
            json.dumps({'steps': [{'id': 'x' + str(i), 'task': 'qa'} for i in range(5)]}),
        ]
        for plan in invalid:
            with self.subTest(plan=plan):
                self.create.reset_mock()
                self.responses([plan])
                response = self.post({'prompt': '解释哈希碰撞', 'document_ids': [self.doc.id]})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(self.create.call_count, 1)
                self.assertEqual(response.json()['orchestration']['error']['code'], 'planning_error')
        self.assertFalse(GeneratedContent.objects.exists())

    def test_maximum_length_plan_finishes_within_graph_recursion_limit(self):
        plan = {'steps': [{'id': 'step' + str(i), 'task': 'qa'} for i in range(4)]}
        self.responses([json.dumps(plan), *([ANSWER, PASS] * 4)])
        response = self.post({'prompt': '哈希碰撞', 'document_ids': [self.doc.id]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['orchestration']['status'], 'completed')
        self.assertEqual(len(response.json()['contents']), 4)

    @override_settings(AGENT_MAX_LLM_CALLS=1)
    def test_planner_and_workers_share_one_call_budget(self):
        self.responses([json.dumps({'steps': [{'id': 'step1', 'task': 'qa'}]})])
        response = self.post({'prompt': '哈希碰撞', 'document_ids': [self.doc.id]})
        self.assertEqual(response.status_code, 504)
        self.assertEqual(response.json()['orchestration']['metrics']['llm_calls'], 1)
        self.assertEqual(self.create.call_count, 1)
        self.assertFalse(GeneratedContent.objects.exists())

    def test_missing_usage_is_recorded_as_unknown(self):
        response = self.response(ANSWER)
        response.usage = None
        self.create.side_effect = [response, self.response(PASS)]
        result = self.explicit().json()
        metrics = result['orchestration']['metrics']
        self.assertEqual(metrics['llm_calls'], 2)
        self.assertEqual(metrics['usage_reported_calls'], 1)
        self.assertFalse(metrics['usage_complete'])
        self.assertEqual(metrics['prompt_tokens'], 20)

    def test_invalid_requests_never_create_runs_or_call_model(self):
        invalid = [[], None, {'prompt': []}, {'type': []}, {'type': 'unknown'},
                   {'document_ids': [True]}, {'document_ids': [-1]}, {'document_ids': [999999]},
                   {'question_count': True}, {'question_count': 21}, {'style': []},
                   {'type': 'extract'}, {'type': 'qa', 'prompt': 'x', 'question_type': 'bad'}]
        for data in invalid:
            with self.subTest(data=data):
                self.assertEqual(self.post(data).status_code, 400)
        self.assertFalse(AgentRun.objects.exists())
        self.create.assert_not_called()

    @override_settings(AGENT_MAX_LLM_CALLS=1)
    def test_nested_rag_uses_shared_budget_and_never_persists_unverified_answer(self):
        self.responses([ANSWER])
        response = self.explicit()
        self.assertEqual(response.status_code, 504)
        run = response.json()['orchestration']
        self.assertEqual(run['status'], 'budget_exceeded')
        self.assertEqual(run['metrics']['llm_calls'], 1)
        self.assertEqual(self.create.call_count, 1)
        self.assertFalse(GeneratedContent.objects.exists())
        self.assertIsNone(current_runtime())

    def test_dependencies_skip_insufficient_evidence_and_independent_work_continues(self):
        plan = {'steps': [
            {'id': 's', 'task': 'summary'},
            {'id': 'dependent', 'task': 'question', 'depends_on': ['s']},
            {'id': 'independent', 'task': 'qa'},
        ]}
        self.responses([json.dumps(plan), '没有引用的内容', '仍然没有引用', ANSWER, PASS])
        response = self.post({'prompt': '哈希碰撞', 'document_ids': [self.doc.id]})
        self.assertEqual(response.status_code, 200)
        run = response.json()['orchestration']
        self.assertEqual(run['status'], 'partial')
        self.assertEqual([s['status'] for s in run['steps']],
                         ['insufficient_evidence', 'skipped', 'completed'])
        self.assertEqual(self.create.call_count, 5)

    def test_model_timeout_does_not_replay_step_and_independent_work_continues(self):
        plan = {'steps': [{'id': 's', 'task': 'summary'}, {'id': 'q', 'task': 'qa'}]}
        timeout = APITimeoutError(request=httpx.Request('POST', 'https://example.invalid'))
        self.responses([json.dumps(plan), timeout, ANSWER, PASS])
        response = self.post({'prompt': '哈希碰撞', 'document_ids': [self.doc.id]})
        self.assertEqual(response.status_code, 200)
        run = response.json()['orchestration']
        self.assertEqual(run['status'], 'partial')
        self.assertEqual(run['steps'][0]['error']['code'], 'model_timeout')
        self.assertEqual(self.create.call_count, 4)
        self.assertEqual(GeneratedContent.objects.count(), 1)
        self.assertFalse(run['metrics']['usage_complete'])
        for call in self.client_factory.call_args_list:
            self.assertEqual(call.kwargs['max_retries'], 0)

    def test_expired_budget_stops_before_next_stage(self):
        def slow_response(**kwargs):
            current_runtime().started -= 1000
            return self.response(ANSWER)
        self.create.side_effect = slow_response
        response = self.explicit()
        self.assertEqual(response.status_code, 504)
        self.assertEqual(self.create.call_count, 1)
        self.assertFalse(GeneratedContent.objects.exists())

    @override_settings(LLM_PROVIDERS={'default_provider': 'test', 'test': {}})
    def test_model_unavailable_is_not_insufficient_evidence(self):
        response = self.explicit()
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['orchestration']['error']['code'], 'model_unavailable')
        self.create.assert_not_called()

    def test_extract_and_expand_keep_document_api_contract(self):
        for task, endpoint in [('extract', 'extract'), ('expand', 'expand')]:
            with self.subTest(task=task):
                self.responses(['整理后的文档'])
                response = self.post({'content': '哈希碰撞'},
                                     f'/api/documents/{self.doc.id}/{endpoint}/')
                self.assertEqual(response.status_code, 200)
                payload = response.json()
                self.assertEqual(payload['content'], '整理后的文档')
                self.assertEqual(payload['document']['id'], self.doc.id)
                self.assertEqual(payload['orchestration']['task'], task)
                self.assertEqual(GeneratedContent.objects.latest('id').rag_metadata['orchestrator_run_id'],
                                 payload['orchestration']['run_id'])

    def test_capabilities_and_missing_run(self):
        response = self.client.get('/api/agent/capabilities/')
        self.assertEqual(len(response.json()['agents']), 10)
        self.assertEqual(self.client.get('/api/agent/runs/00000000-0000-0000-0000-000000000000/').status_code, 404)

    def test_internal_failure_is_not_reported_as_a_bad_plan_or_exposed(self):
        with patch('apps.knowledge.services.orchestrator.get_orchestrator_graph') as graph:
            graph.return_value.invoke.side_effect = RuntimeError('private backend details')
            response = self.explicit()
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()['orchestration']['error']['code'], 'orchestration_error')
        self.assertNotIn('private backend details', response.content.decode())
        self.assertEqual(AgentRun.objects.get().status, 'failed')
        self.assertIsNone(current_runtime())

    def test_nested_runtime_isolation_and_budget(self):
        outer = AgentRuntime('outer', 1, 30)
        inner = AgentRuntime('inner', 1, 30)
        with runtime_scope(outer):
            outer.begin_call('test', 'model')
            with self.assertRaises(BudgetExceeded):
                outer.begin_call('test', 'model')
            with runtime_scope(inner):
                self.assertIs(current_runtime(), inner)
            self.assertIs(current_runtime(), outer)
        self.assertIsNone(current_runtime())

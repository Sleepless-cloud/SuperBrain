import json
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.test import TestCase

from apps.knowledge.models import Document, DocumentChunk, GeneratedContent
from apps.knowledge.services.generator import generate_summary
from apps.knowledge.services.rag import INSUFFICIENT, run_rag
from apps.knowledge.services.search import SearchService, locate_chunk_in_document

PASS = '{"supported": true, "issues": []}'
FAIL = '{"supported": false, "issues": ["所引用的片段未说明这项结论"]}'


class RAGTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.text = '哈希碰撞是不同输入得到相同哈希值的情况。可以用链地址法处理碰撞。'
        cls.doc = Document.objects.create(title='数据结构笔记', status='ready',
                                          markdown_content='开篇。\n' + '课程说明。' * 1000 + cls.text)
        DocumentChunk.objects.create(document=cls.doc, chunk_index=0, content='课程说明和教学安排。')
        cls.chunk = DocumentChunk.objects.create(document=cls.doc, chunk_index=1, content=cls.text)
        cls.other = Document.objects.create(title='其他课程', status='ready', markdown_content='二叉树用于存储数据。')
        DocumentChunk.objects.create(document=cls.other, chunk_index=0, content='二叉树用于存储数据。')

    def run_graph(self, query='哈希碰撞是什么？', scope=None):
        return run_rag(query, scope or [], '你是知识库助手。', '回答问题。')

    def test_chinese_question_retrieves_late_chunk(self):
        hits = SearchService().search('哈希碰撞是什么？')
        self.assertEqual(hits[0]['chunk_id'], self.chunk.id)
        self.assertGreater(hits[0]['char_offset'], 4000)

    def test_selected_scope_is_strict_including_empty_scope(self):
        self.assertEqual(SearchService().search('哈希碰撞', document_ids=[self.other.id]), [])
        self.assertEqual(SearchService().search('哈希碰撞', document_ids=[]), [])

    @patch('apps.knowledge.services.rag.call_llm_required')
    def test_summary_includes_late_evidence_without_a_search_query(self, llm):
        llm.side_effect = ['课程说明介绍教学安排。[S1]\n\n哈希碰撞可使用链地址法处理。[S2]', PASS]
        gen = generate_summary([self.doc.id])
        self.assertEqual(gen.rag_metadata['status'], 'grounded')
        self.assertEqual({c['chunk_id'] for c in gen.citations},
                         {self.chunk.id, self.doc.chunks.get(chunk_index=0).id})

    def test_single_chinese_character_can_be_searched(self):
        self.assertEqual(SearchService().search('桶'), [])
        self.assertEqual(SearchService().search('撞')[0]['chunk_id'], self.chunk.id)

    def test_location_follows_chunk_not_first_query_occurrence(self):
        doc = Document.objects.create(title='重复词', status='ready', markdown_content='哈希碰撞的目录。\n' + self.text)
        chunk = DocumentChunk.objects.create(document=doc, chunk_index=1, content=self.text)
        location = locate_chunk_in_document(doc, chunk, '哈希碰撞')
        self.assertEqual(location['char_offset'], len('哈希碰撞的目录。\n'))

    @patch('apps.knowledge.services.rag.call_llm_required')
    def test_api_returns_and_persists_clickable_citation_snapshot(self, llm):
        llm.side_effect = ['不同输入产生相同哈希值即哈希碰撞。[S1]', PASS]
        response = self.client.post('/api/generate/', json.dumps({
            'type': 'qa', 'prompt': '哈希碰撞是什么？', 'document_ids': [self.doc.id],
        }), content_type='application/json')
        self.assertEqual(response.status_code, 200)
        answer = response.json()['content']
        citation = answer['citations'][0]
        self.assertEqual(citation['chunk_id'], self.chunk.id)
        self.assertEqual(citation['quote'], self.text)
        self.assertEqual(answer['rag']['status'], 'grounded')
        self.assertIn('[[1]](/documents/?', answer['content'])
        self.assertIn('<a href="/documents/?', answer['content_html'])
        params = parse_qs(urlsplit(citation['url']).query)
        self.assertEqual(params['doc'], [str(self.doc.id)])
        self.assertEqual(params['chunk'], [str(self.chunk.id)])
        saved = GeneratedContent.objects.get(id=answer['id'])
        self.chunk.content = '已编辑的内容'
        self.chunk.save()
        saved.refresh_from_db()
        self.assertEqual(saved.citations[0]['quote'], self.text)
        history = self.client.get('/api/generated/').json()
        self.assertEqual(history['items'][0]['citations'], saved.citations)

    @patch('apps.knowledge.services.rag.call_llm_required')
    def test_invalid_source_number_is_repaired_once(self, llm):
        llm.side_effect = ['哈希碰撞。[S99]', '哈希碰撞是不同输入哈希值相同。[S1]', PASS]
        result = self.run_graph()
        self.assertEqual(llm.call_count, 3)
        self.assertEqual(result['metadata']['generation_attempts'], 2)
        self.assertEqual(result['metadata']['status'], 'grounded')
        self.assertNotIn('S99', result['content'])

    @patch('apps.knowledge.services.rag.call_llm_required')
    def test_unsupported_claim_with_real_source_is_not_returned(self, llm):
        llm.side_effect = ['哈希碰撞可以解决所有计算问题。[S1]', FAIL] * 2
        result = self.run_graph()
        self.assertEqual(llm.call_count, 4)
        self.assertEqual(result['content'], INSUFFICIENT)
        self.assertEqual(result['citations'], [])
        self.assertEqual(result['metadata']['status'], 'insufficient_evidence')

    @patch('apps.knowledge.services.rag.call_llm_required')
    def test_uncited_answers_are_not_given_automatic_citations(self, llm):
        llm.return_value = '哈希碰撞是不同输入得到相同哈希值的情况。'
        result = self.run_graph()
        self.assertEqual(llm.call_count, 2)
        self.assertEqual(result['content'], INSUFFICIENT)
        self.assertEqual(result['citations'], [])

    @patch('apps.knowledge.services.rag.call_llm_required')
    def test_malformed_verifier_result_fails_closed(self, llm):
        llm.side_effect = ['哈希碰撞。[S1]', '{"supported": "true", "issues": []}'] * 2
        self.assertEqual(self.run_graph()['content'], INSUFFICIENT)

    @patch('apps.knowledge.services.rag.llm_available', return_value=True)
    @patch('apps.knowledge.services.rag.call_llm_required')
    def test_query_rewrite_recovers_and_is_bounded(self, llm, available):
        llm.side_effect = ['哈希碰撞', '哈希碰撞是不同输入哈希值相同。[S1]', PASS]
        result = self.run_graph('hash conflict')
        self.assertEqual(result['metadata']['retrieval_attempts'], 2)
        self.assertEqual(result['metadata']['status'], 'grounded')

    @patch('apps.knowledge.services.rag.llm_available', return_value=True)
    @patch('apps.knowledge.services.rag.call_llm_required', return_value='hash conflict')
    def test_rewrite_cannot_escape_selected_document_scope(self, llm, available):
        result = self.run_graph('哈希碰撞', [self.other.id])
        self.assertEqual(result['content'], INSUFFICIENT)
        self.assertEqual(result['metadata']['retrieval_attempts'], 2)
        self.assertEqual(llm.call_count, 1)

    @patch('apps.knowledge.services.rag.llm_available', return_value=False)
    @patch('apps.knowledge.services.rag.call_llm_required')
    def test_missing_evidence_needs_no_model_call(self, llm, available):
        self.assertEqual(self.run_graph('xyzzy')['content'], INSUFFICIENT)
        llm.assert_not_called()

    @patch('apps.knowledge.services.rag.call_llm_required')
    def test_question_mode_keeps_interaction_and_explanation_citation(self, llm):
        llm.side_effect = [
            '## 第 1 题\n**题干：** 哈希碰撞指什么？\nA. 输入不同而哈希值相同\n'
            'B. 输入相同\nC. 没有哈希值\nD. 删除数据\n**参考答案：** A\n'
            '**解析：** 哈希碰撞是不同输入得到相同哈希值。[S1]', PASS,
        ]
        response = self.client.post('/api/generate/', json.dumps({
            'type': 'question', 'topic': '哈希碰撞', 'document_ids': [self.doc.id],
        }), content_type='application/json')
        self.assertEqual(response.status_code, 200)
        q = response.json()['content']['questions'][0]
        self.assertEqual(q['answer'], 'A')
        self.assertIn('[[1]](/documents/?', q['explanation'])

    def test_invalid_document_scope_is_a_client_error(self):
        for ids in ('all', [True], [-1], ['1']):
            response = self.client.post('/api/generate/', json.dumps({
                'type': 'qa', 'prompt': '哈希碰撞', 'document_ids': ids,
            }), content_type='application/json')
            self.assertEqual(response.status_code, 400)

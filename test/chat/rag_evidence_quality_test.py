"""Regression cases for evidence lost between retrieval and answer composition."""
import json
import unittest
from unittest.mock import AsyncMock

from models.chat.knowledge_composition import combine_knowledge as compose_evidence


async def combine_knowledge(model, *args, **kwargs):
    async def chat(messages, **_options):
        content = await model.complete(messages)
        return {'success': True, 'data': {'choices': [{'message': {'content': content}}]}}

    model.achat = chat
    return await compose_evidence(model, *args, **kwargs)


class EvidenceQualityTests(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def reply(coverage, *quotes):
        return json.dumps({'coverage': coverage, 'knowledge': [
            {'source': source, 'relevant': True, 'quote': quote, 'text': quote}
            for source, quote in quotes
        ]})

    async def test_incomplete_evidence_is_rechecked_for_different_question_types(self):
        for question, identity, fact in (
            ('测试乙申请到车补了吗？', '车补申请人员：测试乙', '同意，按季度报销。'),
            ('设备 AX-42 为什么停机？', '异常设备：AX-42', '冷却流量低于保护阈值，触发了联锁。'),
            ('合同 HT-19 的质保期限是多久？', '合同编号：HT-19', '质保期自验收之日起二十四个月。'),
        ):
            with self.subTest(question=question):
                model = AsyncMock()
                model.complete.side_effect = [
                    self.reply('partial', (1, identity)),
                    self.reply('complete', (1, identity), (1, fact)),
                ]
                excerpts, stats = {}, {}
                answer, used = await combine_knowledge(
                    model, question, '', [{'document': identity + '\n' + fact}], excerpts=excerpts, stats=stats,
                )
                self.assertEqual(used, [0])
                self.assertIn(fact, answer.split('**结论**')[-1])
                self.assertIn(fact, excerpts[0])
                self.assertEqual(model.complete.await_count, 2)
                self.assertEqual(stats['composition_status'], 'ok')

    async def test_followup_source_is_only_considered_during_review(self):
        model = AsyncMock()
        fact = 'AX-42 因冷却系统流量过低而停机。'
        model.complete.side_effect = [
            self.reply('insufficient'),
            self.reply('complete', (2, fact)),
        ]
        hits = [{'document': '设备的例行点检说明。'}, {'document': fact, 'followup_candidate': True}]
        answer, used = await combine_knowledge(model, 'AX-42 停机原因是什么？', '', hits)
        initial, review = [json.loads(call.args[0][1]['content']) for call in model.complete.await_args_list]
        self.assertNotIn(fact, initial['资料'].values())
        self.assertIn(fact, review['资料'].values())
        self.assertEqual(used, [1])
        self.assertIn(fact, answer)

    async def test_complete_fresh_evidence_skips_review(self):
        current = '合同 HT-19 从验收之日起质保两年。'
        old = '合同 HT-18 从签约之日起质保三年。'
        model = AsyncMock()
        model.complete.return_value = self.reply('complete', (1, current))
        answer, used = await combine_knowledge(
            model, '合同 HT-19 的质保期是多久？', '',
            [{'document': current}, {'document': old, 'followup_candidate': True}],
        )
        self.assertEqual(used, [0])
        self.assertIn(current, answer)
        self.assertNotIn(old, answer)
        self.assertNotIn(old, model.complete.call_args.args[0][1]['content'])
        model.complete.assert_awaited_once()

    async def test_unverified_quote_cannot_complete_answer(self):
        fact = 'AX-42 未通过验收。'
        forged = 'AX-42 已通过验收。'
        model = AsyncMock()
        model.complete.side_effect = [
            self.reply('complete', (1, forged)),
            self.reply('complete', (1, '通过验收')),
        ]
        answer, used = await combine_knowledge(model, 'AX-42 通过验收了吗？', '', [{'document': fact}])
        self.assertEqual(used, [0])
        self.assertIn(fact, answer.split('**结论**')[-1])
        self.assertNotIn(forged, answer)

    async def test_single_turn_cites_original_when_ocr_spaces_are_omitted(self):
        question = '设备 AX-42 为什么停机？'
        source = '设备 AX-42 因冷却流\n量过低， 触发了联 锁。'
        quote = '设备 AX-42 因冷却流量过低，触发了联锁。'
        model = AsyncMock()
        model.complete.return_value = self.reply('complete', (1, quote))
        excerpts = {}
        answer, used = await combine_knowledge(model, question, '', [{'document': source}], excerpts=excerpts)
        self.assertEqual(used, [0])
        self.assertEqual(excerpts[0], source)
        self.assertIn(quote, answer.rsplit('**结论**', 1)[-1])

    async def test_ocr_alignment_does_not_join_numeric_tokens(self):
        model = AsyncMock()
        model.complete.return_value = self.reply('complete', (1, '现场记录 1234。'))
        answer, used = await combine_knowledge(
            model, '现场记录编号是多少？', '', [{'document': '现场记录 12 34。'}],
        )
        self.assertEqual((answer, used), ('', []))

    async def test_ocr_alignment_preserves_paragraph_boundaries(self):
        model = AsyncMock()
        model.complete.return_value = self.reply('complete', (1, '甲设备停机。'))
        answer, used = await combine_knowledge(
            model, '甲设备停机了吗？', '', [{'document': '甲设备\n\n停机。'}],
        )
        self.assertEqual((answer, used), ('', []))

    async def test_partial_evidence_cannot_become_a_conclusion(self):
        fact = '测试乙的补助已获批。'
        model = AsyncMock()
        model.complete.return_value = self.reply('partial', (1, fact))
        answer, used = await combine_knowledge(model, '测试乙的补助到账了吗？', '', [{'document': fact}])
        self.assertEqual(used, [0])
        self.assertIn('暂无法确认', answer.split('**结论**')[-1])
        self.assertNotIn(fact, answer.split('**结论**')[-1])

    async def test_review_rejects_an_unrelated_previous_source(self):
        model = AsyncMock()
        model.complete.return_value = self.reply('insufficient')
        hits = [{'document': '合同 HT-18 质保期三年。', 'followup_candidate': True}]
        self.assertEqual(await combine_knowledge(model, '设备 AX-42 为什么停机？', '', hits), ('', []))
        model.complete.assert_awaited_once()

    async def test_late_rerank_window_reaches_composition(self):
        decision = '审批回复：同意申请。'
        prefix = '其他背景。' * 400
        model = AsyncMock(return_value=None)
        model.complete.return_value = json.dumps({'knowledge': []})
        await combine_knowledge(model, '申请材料说明', '',
                                [{'document': prefix + decision, 'rerank_window': (len(prefix), len(prefix + decision))}])
        payload = json.loads(model.complete.call_args.args[0][1]['content'])
        self.assertIn(decision, payload['资料']['1'])


class RetrievalQualityTests(unittest.TestCase):
    def test_filter_preserves_legacy_aliases_without_false_exclusions(self):
        from models.rag.planning import chroma_business_filter

        self.assertEqual(chroma_business_filter({'department': '华东', 'effective_year': '2025'}),
                         {'$or': [{'department': '华东'}, {'部门': '华东'}]})

    def test_dense_query_keeps_meaningful_phrase(self):
        from models.rag.retrieval import _query_plan

        _, queries = _query_plan(['AX-42设备冷却流量异常怎么处理？'], 5)
        self.assertEqual(queries, ['AX-42设备冷却流量异常怎么处理？', 'ax-42 设备 冷却 流量'])

    def test_filtered_bm25_scores_match_rebuilt_index(self):
        from models.rag.index import _InvertedIndex

        corpus = _InvertedIndex(['维修手册', '报销制度', '维修手册和制度'], [{}, {}, {}])
        reduced = _InvertedIndex([corpus.documents[i] for i in (0, 2)], [{}, {}])
        terms = ['维修', '制度']
        result = corpus.bm25_score(terms, 1.5, .75, {0, 2})
        self.assertEqual({0: result[0], 1: result[2]}, reduced.bm25_score(terms, 1.5, .75))

    def test_chroma_filter_and_embedding_reuse_use_installed_client(self):
        import chromadb
        from chromadb.config import Settings
        from chromadb.telemetry.product.posthog import Posthog
        from unittest.mock import patch
        from client.chromadb_client import ChromaDBMain
        from models.rag.planning import chroma_business_filter

        class Embedding:
            def __init__(self):
                self.calls = 0

            def __call__(self, input):
                self.calls += 1
                return [[0.0, 0.0] for _ in input]

        embedding = Embedding()
        cache = {}
        where = chroma_business_filter({'department': '测试部门'})
        with patch.object(Posthog, 'capture', return_value=None):
            client = chromadb.EphemeralClient(Settings(is_persistent=False, anonymized_telemetry=False))
            for name in ('qa_rag_filter_first', 'qa_rag_filter_second'):
                db = ChromaDBMain.__new__(ChromaDBMain)
                db.collection_name = name
                db.collection = client.create_collection(name, embedding_function=embedding)
                db.embedding_model = embedding
                db.embed_fn = embedding
                db.collection.add(ids=[str(i) for i in range(60)] + ['expected'],
                                  embeddings=[[0., .001 * (i+1)] for i in range(60)] + [[1., 0.]],
                                  metadatas=[{'department': '其他'}] * 60 + [{'部门': '测试部门'}])
                self.assertNotIn('expected', db.query_documents(['测试'], 60)['ids'][0])
                self.assertEqual(db.query_documents(['测试'], 60, where=where,
                                                    embedding_cache=cache)['ids'], [['expected']])
        self.assertEqual(embedding.calls, 3)

"""固定 SQL/RAG 并行与单分支故障契约，不访问外部服务。"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
import threading
from types import SimpleNamespace
import uuid
import unittest

from agent.agent_sqlsearch.timing import TimingCallbackHandler
from models.chat.search_orchestration import execute_search_branches
from models.rag.budget import RetrievalStopped, checkpoint


class ParallelSearchReliabilityTest(unittest.IsolatedAsyncioTestCase):
    async def run_branches(self, failed=None, progress_events=None, **options):
        barrier = threading.Barrier(2, timeout=2)

        def sql(*args, **kwargs):
            if options.get("database_search") is False:
                raise AssertionError("database search ran with the switch off")
            barrier.wait()
            if failed == 'sql':
                raise RuntimeError('synthetic SQL failure')
            args[4].update(status='ok', has_data=True)
            callback = kwargs.get('on_progress')
            if callback:
                callback({
                    "id": "test-sql-query",
                    "text": "数据库查询完成",
                    "status": "completed",
                })
            return '已确认人数265人'

        def rag(*args):
            if options.get("database_search") is not False:
                barrier.wait()
            if failed == 'rag':
                raise RuntimeError('synthetic retrieval failure')
            args[3]['status'] = 'ok'
            return [{'text': '制度证据'}]

        async def await_result(_request, coroutine):
            return await coroutine

        async def unused(*args, **kwargs):
            raise AssertionError('hybrid should not need another routing model call')

        request = SimpleNamespace(state=SimpleNamespace(
            chat_progress_callback=(progress_events.append if progress_events is not None else None),
        ))

        with ThreadPoolExecutor(max_workers=1) as executor:
            return await asyncio.wait_for(execute_search_branches(
                request, content='人数及制度', rag_base_content='人数及制度', history=[], previous_history=[],
                client=object(), namecode=None, config={'sql_enabled': True, 'rag_enabled': True},
                default_collection='synthetic', sql_mode='toolkit', rewrite_history_rounds=2,
                rewrite_enabled=False, rewrite_conversation_query=unused,
                classify_search_intent=lambda question: 'hybrid',
                build_sql_question=lambda content, rewritten, intent: content,
                search_sql_agent=sql, retrieve_documents=rag,
                build_rag_content=lambda base, hits, **kwargs: '知识证据',
                require_sql_query=lambda *args: False, choose_search_evidence=unused,
                sql_executor=executor, run_in_threadpool=asyncio.to_thread, await_with_disconnect=await_result,
                **options,
            ), timeout=3)

    async def test_enabled_branches_overlap_and_keep_both_evidence(self):
        result = await self.run_branches()
        self.assertTrue(result['combine_sql_and_rag'])
        self.assertIn('265', result['sql_answer'])
        self.assertEqual(result['hits'], [{'text': '制度证据'}])

    async def test_database_switch_off_runs_only_vector_search(self):
        progress = []
        result = await self.run_branches(progress_events=progress, database_search=False)
        self.assertEqual(result['sql_stats']['status'], 'skipped')
        self.assertEqual(result['hits'], [{'text': '制度证据'}])
        self.assertFalse(any(event.get('id') == 'sql-branch' for event in progress))

    async def test_database_switch_on_keeps_both_branches(self):
        result = await self.run_branches(database_search=True)
        self.assertTrue(result['combine_sql_and_rag'])

    async def test_rewrite_and_search_result_share_trace_id(self):
        with self.assertLogs("models.chat.search_orchestration", level="INFO") as captured:
            await self.run_branches()
        rewrite = next(line for line in captured.output if "stage=query_rewrite" in line)
        result = next(line for line in captured.output if "stage=search_result" in line)
        trace = rewrite.split("trace_id=", 1)[1].split()[0]
        self.assertIn(f"trace_id={trace}", result)
        self.assertIn("rewritten=False", rewrite)
        self.assertNotIn("已确认人数", result)

    async def test_sql_failure_keeps_retrieval(self):
        result = await self.run_branches('sql')
        self.assertEqual(result['sql_stats']['status'], 'failed')
        self.assertTrue(result['hits'])
        self.assertEqual(result['injected_content'], '知识证据')

    async def test_retrieval_failure_keeps_sql(self):
        result = await self.run_branches('rag')
        self.assertEqual(result['rag_stats']['status'], 'failed')
        self.assertIn('265', result['sql_answer'])
        self.assertFalse(result['no_search_result'])

    async def test_progress_reports_real_branch_activity(self):
        progress = []
        await self.run_branches(progress_events=progress)
        texts = [event['text'] for event in progress]
        self.assertIn('正在查询业务数据库', texts)
        self.assertIn('正在检索知识库', texts)
        self.assertIn('SQL Agent 查询完成', texts)
        self.assertTrue(any(text.startswith('知识库检索完成') for text in texts))
        for event_id in ('sql-branch', 'rag-branch'):
            branch_events = [event for event in progress if event.get('id') == event_id]
            self.assertEqual([event['status'] for event in branch_events], ['running', 'completed'])

    async def test_nl2sql_clarification_does_not_wait_for_rag(self):
        await self.assert_nl2sql_returns_while_retrieval_worker_is_active(True)

    async def assert_nl2sql_returns_while_retrieval_worker_is_active(self, needs_clarification):
        started = threading.Event()
        release = threading.Event()
        stopped = threading.Event()
        question = '园区有多少台设备？'
        answer = '要统计在用设备还是全部设备？' if needs_clarification else '园区共有 12 台设备。'

        async def sql(*args):
            self.assertTrue(await asyncio.to_thread(started.wait, 1))
            stats = args[4]
            stats.update(status='ok', has_data=not needs_clarification)
            stats.update({'topic_status': 'clarify'} if needs_clarification else {'answer_complete': True})
            return answer

        def retrieve(*_args):
            started.set()
            if not release.wait(3):
                raise AssertionError('request waited for the retrieval worker')
            try:
                checkpoint()
            except RetrievalStopped:
                stopped.set()
                raise
            return [{'document': 'late retrieval result'}]

        async def consume(_, operation):
            return await operation

        def forbidden(*_args, **_kwargs):
            raise AssertionError('discarded evidence should not be used')

        try:
            result = await asyncio.wait_for(execute_search_branches(
                SimpleNamespace(), content=question, rag_base_content=question, history=[], previous_history=[],
                client=None, namecode=None, config={'rag_enabled': True}, default_collection='docs',
                sql_mode='agent_nl2sql', rewrite_history_rounds=2, rewrite_enabled=False,
                rewrite_conversation_query=forbidden, classify_search_intent=lambda *_: 'structured',
                build_sql_question=lambda *_: question, search_sql_agent=forbidden, retrieve_documents=retrieve,
                build_rag_content=forbidden, require_sql_query=lambda *_: False, choose_search_evidence=forbidden,
                sql_executor=None, run_in_threadpool=asyncio.to_thread, await_with_disconnect=consume,
                async_search_sql_agent=sql, sql_slots=asyncio.Semaphore(1),
            ), timeout=2)
            self.assertTrue(started.is_set())
            self.assertEqual(result['sql_answer'], answer)
            self.assertEqual(result['hits'], [])
            self.assertEqual(result['rag_stats']['status'], 'skipped')
        finally:
            release.set()
        self.assertTrue(await asyncio.to_thread(stopped.wait, 1))

    def test_sql_agent_callback_reports_steps_without_query_content(self):
        progress = []
        handler = TimingCallbackHandler(on_progress=progress.append)
        llm_run, query_run = uuid.uuid4(), uuid.uuid4()

        handler.on_llm_start({}, [], run_id=llm_run)
        handler.on_llm_end(None, run_id=llm_run)
        handler.on_tool_start(
            {'name': 'sql_db_query'}, 'SELECT private_column FROM private_table',
            run_id=query_run,
        )
        handler.on_tool_end('{"rows":[{"value":"private query result"}]}', run_id=query_run)

        self.assertEqual([event['status'] for event in progress], [
            'running', 'completed', 'running', 'completed',
        ])
        self.assertIn('SQL Agent 第1轮模型分析', progress[0]['text'])
        self.assertIn('数据库查询完成', progress[-1]['text'])
        self.assertNotIn('private', ''.join(event['text'] for event in progress))

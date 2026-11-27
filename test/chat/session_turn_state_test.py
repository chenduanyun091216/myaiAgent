import asyncio
import unittest

from models.chat.turn_state import append_user_turn, complete_non_stream_turn, save_user_turn
from models.exceptions import ServiceUnavailableException


class CancelledStreamPersistenceTest(unittest.IsolatedAsyncioTestCase):
    async def test_repeated_cancel_finishes_one_partial_message_save(self):
        from unittest.mock import AsyncMock
        import time
        from models.chat.generation import stream_llm_answer
        from utils.async_boundary import call_service

        emitted, saving, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
        saved = []

        class Client:
            async def astream(self, *args, **kwargs):
                yield {'type': 'text', 'content': 'partial'}
                await asyncio.Event().wait()

        class Session:
            async def save_message(self, *args, **kwargs):
                saving.set()
                await release.wait()
                saved.append((args, kwargs))
                return True

        async def consume():
            async for _event in stream_llm_answer(
                AsyncMock(is_disconnected=AsyncMock(return_value=False)), Client(), [],
                session_service=Session(), session_id='qa', started_at=time.perf_counter(),
                presence_penalty=1, temperature=None, top_p=None, namecode=None, attachments=[],
                run_in_threadpool=call_service,
            ):
                emitted.set()

        task = asyncio.create_task(consume())
        await asyncio.wait_for(emitted.wait(), 1)
        await asyncio.sleep(0)
        task.cancel()
        await asyncio.wait_for(saving.wait(), 1)
        task.cancel()
        await asyncio.sleep(0.01)
        self.assertFalse(task.done())
        release.set()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0][0], ('qa', 'assistant', 'partial'))
        self.assertTrue(saved[0][1]['extra']['stopped'])


class SessionTurnStateTest(unittest.TestCase):
    def test_append_user_turn_keeps_previous_snapshot_and_attachment_shape(self):
        history = [{'role': 'user', 'content': '旧问题'}]
        attachments = [{'file_id': 'a' * 32}]

        previous, updated = append_user_turn(history, '新问题', attachments)

        self.assertIs(updated, history)
        self.assertEqual(previous, [{'role': 'user', 'content': '旧问题'}])
        self.assertEqual(updated[-1], {
            'role': 'user', 'content': '新问题', 'attachments': attachments,
        })
        updated.append({'role': 'assistant', 'content': '后续消息'})
        self.assertEqual(len(previous), 1)

    def test_append_user_turn_omits_empty_attachments(self):
        previous, updated = append_user_turn([], '新问题', [])

        self.assertEqual(previous, [])
        self.assertEqual(updated, [{'role': 'user', 'content': '新问题'}])

    def test_save_user_turn_preserves_session_service_call_contract(self):
        calls = []

        class SessionService:
            def save_message(self, *args, **kwargs):
                calls.append((args, kwargs))
                return True

        async def run_in_threadpool(function, *args, **kwargs):
            return function(*args, **kwargs)

        attachments = [{'file_id': 'b' * 32}]
        saved = asyncio.run(save_user_turn(
            SessionService(), 'session-1', '新问题', attachments,
            run_in_threadpool=run_in_threadpool,
        ))

        self.assertTrue(saved)
        self.assertEqual(calls, [(('session-1', 'user', '新问题'), {'extra': {'attachments': attachments}})])

    def test_complete_non_stream_turn_keeps_persist_summary_count_order(self):
        calls = []

        class SessionService:
            def save_message(self, *args, **kwargs):
                calls.append(('save', args, kwargs))
                return True

            def message_count(self, session_id):
                calls.append(('count', session_id))
                return 3

        async def run_in_threadpool(function, *args, **kwargs):
            return function(*args, **kwargs)

        async def schedule_summary(*args, **kwargs):
            calls.append(('summary', args[2]))

        count = asyncio.run(complete_non_stream_turn(
            SessionService(), object(), 'session-1', '回答', {'sql_stats': {'status': 'ok'}},
            'alice', summarize_rounds=10, run_in_threadpool=run_in_threadpool,
            schedule_summary=schedule_summary,
        ))

        self.assertEqual(count, 3)
        self.assertEqual([call[0] for call in calls], ['save', 'summary', 'count'])
        self.assertEqual(calls[0][2], {'extra': {'sql_stats': {'status': 'ok'}}})

    def test_complete_non_stream_turn_stops_on_assistant_save_failure(self):
        calls = []

        class SessionService:
            def save_message(self, *_args, **_kwargs):
                calls.append('save')
                return False

            def message_count(self, _session_id):
                calls.append('count')
                return 0

        async def run_in_threadpool(function, *args, **kwargs):
            return function(*args, **kwargs)

        async def schedule_summary(*_args, **_kwargs):
            calls.append('summary')

        with self.assertRaisesRegex(ServiceUnavailableException, '会话存储服务暂时不可用'):
            asyncio.run(complete_non_stream_turn(
                SessionService(), object(), 'session-1', '回答', {}, 'alice',
                summarize_rounds=10, run_in_threadpool=run_in_threadpool,
                schedule_summary=schedule_summary,
            ))
        self.assertEqual(calls, ['save'])


if __name__ == '__main__':
    unittest.main()

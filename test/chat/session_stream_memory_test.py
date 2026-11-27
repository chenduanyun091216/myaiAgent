"""Authenticated streams must construct memory tasks before iteration starts."""
import asyncio
import unittest
import uuid
from unittest.mock import AsyncMock, Mock, patch

from views import session_view


class SessionStreamMemoryTest(unittest.TestCase):
    def test_authenticated_stream_constructs_background_with_turn_id(self):
        for mode in ('llm', 'search'):
            with self.subTest(mode=mode):
                request = Mock()
                request.json = AsyncMock(return_value={
                    'session_id': 'test-session', 'content': 'hello', 'mode': mode,
                })
                session = Mock()
                session.bind_user_session.return_value = True
                with patch.object(session_view, '_manager_chat_user_async',
                                  AsyncMock(return_value=({'username': 'tester'}, None))), \
                     patch.object(session_view, '_manager_session_access_error',
                                  AsyncMock(return_value=None)), \
                     patch.object(session_view, '_attachment_refs', return_value=[]), \
                     patch.object(session_view, '_session_service', return_value=session), \
                     patch.object(session_view, 'AbaoMemoryService'), \
                     patch.object(session_view, 'get_llm_client') as client:
                    response = asyncio.run(session_view.session_chat_stream(request))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.media_type, 'text/event-stream')
                expected = uuid.uuid5(uuid.NAMESPACE_URL, 'tester:test-session:hello').hex
                self.assertEqual(response.background.args[3], expected)
                client.assert_not_called()

    def test_withdrawn_reference_prevents_sending_prepared_prompt_to_model(self):
        from models.chat.search_stream import stream_search_answer

        async def call(fn, *args, **kwargs):
            return fn(*args, **kwargs)

        async def collect():
            request = Mock()
            request.is_disconnected = AsyncMock(return_value=False)
            payload = {
                "messages": [{"role": "user", "content": "撤回的证据"}],
                "rag_references": [{"id": "removed", "collection": "private", "document": "撤回的证据"}],
                "_reference_hits": [{"id": "removed", "collection": "private", "metadata": {}}],
                "sql_answer": "仍可展示的查询结果",
            }
            return [event async for event in stream_search_answer(
                request, payload, session_service=Mock(message_count=Mock(return_value=2)),
                session_id="fixture", namecode="alice",
                data={}, attachments=[], default_name_code="", started_at=0, get_client=model,
                run_in_threadpool=call, rag_username="alice",
            )]

        model = Mock()
        with patch("models.chat.search_stream._visible_reference_keys", return_value=set()):
            result = "\n".join(asyncio.run(collect()))
        model.assert_not_called()
        self.assertIn("仍可展示的查询结果", result)
        self.assertNotIn("撤回的证据", result)

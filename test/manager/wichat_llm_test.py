import asyncio
import json
import unittest
from unittest.mock import patch
from starlette.requests import Request
from views import wichat_view


class WiChatLlmTest(unittest.IsolatedAsyncioTestCase):
    async def collect(self, client, timeout=False):
        async def receive():
            return {'type': 'http.request', 'body': json.dumps({'prompt': 'qa'}).encode()}
        request = Request({'type': 'http', 'method': 'POST', 'path': '/qa', 'headers': []}, receive)
        class Service:
            def ensure_sendable(self, *_args):
                pass
        original_timeout = asyncio.timeout
        with patch.object(wichat_view, '_actor', return_value={'username':'qa'}), patch.object(wichat_view, '_svc', return_value=Service()), patch.object(wichat_view, 'get_llm_client', return_value=client), patch.object(wichat_view.asyncio, 'timeout', side_effect=lambda seconds: original_timeout(.02 if timeout else seconds)):
            response = await wichat_view.chat_llm(request, 'qa')
            return [event async for event in response.body_iterator]

    async def test_timeout_closes_upstream_and_reports_error(self):
        class Client:
            closed = False
            async def astream(self, **_kwargs):
                try:
                    await asyncio.sleep(10)
                    yield {'type':'text', 'content':'late'}
                finally:
                    self.closed = True
        client = Client()
        events = await self.collect(client, timeout=True)
        self.assertTrue(client.closed)
        self.assertIn('event: error', ''.join(events))
        self.assertIn('超时', ''.join(events))
        self.assertNotIn('event: done', ''.join(events))

    async def test_upstream_error_closes_suspended_generator(self):
        class Client:
            closed = False
            async def astream(self, **_kwargs):
                try:
                    yield {'type':'error', 'error':'service unavailable'}
                    await asyncio.sleep(10)
                finally:
                    self.closed = True
        client = Client()
        events = await self.collect(client)
        self.assertTrue(client.closed)
        self.assertIn('service unavailable', ''.join(events))

    async def test_success_emits_delta_and_done(self):
        class Client:
            async def astream(self, **_kwargs):
                yield {'type':'text', 'content':'qa '}
                await asyncio.sleep(.001)
                yield {'type':'text', 'content':'answer'}
                yield {'type':'usage', 'usage':{'prompt_tokens':7,'completion_tokens':2,'total_tokens':9}}
        events = await self.collect(Client())
        self.assertIn('event: delta', events[0])
        done = json.loads(events[-1].split('data: ',1)[1])
        self.assertEqual(done['token_usage'], {'prompt_tokens':7,'completion_tokens':2,'total_tokens':9})
        self.assertGreater(done['generation_seconds'], 0)
        self.assertGreaterEqual(done['elapsed_seconds'], 0)

    async def test_quoted_attachment_text_is_resolved_server_side_for_llm(self):
        captured = {}

        class Request:
            async def json(self):
                return {'prompt': '总结附件', 'reply_to_id': 7, 'context': '旧的客户端摘要'}

        class Service:
            def ensure_sendable(self, *_args):
                pass

        class Client:
            async def astream(self, **kwargs):
                captured.update(kwargs)
                yield {'type': 'text', 'content': '完成'}

        with patch.object(wichat_view, '_actor', return_value={'username': 'alice'}), \
                patch.object(wichat_view, '_svc', return_value=Service()), \
                patch.object(wichat_view, 'quoted_message_context', return_value=('引用附件 OCR：扫描件文字', True)) as quote, \
                patch.object(wichat_view, 'get_llm_client', return_value=Client()):
            response = await wichat_view.chat_llm(Request(), 'c1')
            events = [event async for event in response.body_iterator]

        quote.assert_called_once()
        self.assertIn('扫描件文字', str(captured['messages']))
        self.assertNotIn('旧的客户端摘要', str(captured['messages']))
        self.assertIn('附件中的文字', captured['messages'][0]['content'])
        self.assertIn('event: done', ''.join(events))

    async def test_uploaded_attachment_text_is_resolved_from_own_message(self):
        captured = {}

        class Request:
            async def json(self):
                return {'prompt': '识别图片内容', 'attachment_message_id': 8}

        class Service:
            def ensure_sendable(self, *_args): pass
            def quoted_message(self, *_args): return {'sender': 'alice', 'attachment_id': 'file-1'}

        class Client:
            async def astream(self, **kwargs):
                captured.update(kwargs)
                yield {'type': 'text', 'content': '完成'}

        with patch.object(wichat_view, '_actor', return_value={'username': 'alice'}), \
                patch.object(wichat_view, '_svc', return_value=Service()), \
                patch.object(wichat_view, 'quoted_message_context', return_value=('附件图片的识别文本如下：\n表格文字', True)), \
                patch.object(wichat_view, 'get_llm_client', return_value=Client()):
            response = await wichat_view.chat_llm(Request(), 'c1')
            events = [event async for event in response.body_iterator]

        self.assertIn('表格文字', str(captured['messages']))
        self.assertIn('附件中的文字', captured['messages'][0]['content'])
        self.assertIn('event: done', ''.join(events))

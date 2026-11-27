"""Managed LangChain HTTP, with controlled upstreams only."""
import asyncio
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from agent import llm, llm_gate
from agent.async_llm_transport import GatedAsyncTransport
from client.async_resources import async_resource_scope
from test.storage.network_guard import network_guard


class AsyncAgentTransportTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(network_guard())

    async def test_sdk_models_share_a_loop_client_and_reject_upstream_cookies(self):
        seen = []

        def upstream(request):
            seen.append((request.headers.get('authorization'), request.headers.get('cookie'), request.url.path))
            return httpx.Response(200, headers={'Set-Cookie': 'qa=private'}, json={
                'id': 'qa', 'object': 'chat.completion', 'created': 0, 'model': 'qa',
                'choices': [{'index': 0, 'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': 'ok'}}],
            })

        with patch.object(llm, 'ENV', 'development'), patch.object(llm, '_SQL_LLM_USE_V2', '0'), \
                patch.object(llm, '_SQL_LLM_BEARER_AUTH', '1'), patch.object(llm, '_SQL_LLM_PATH_PREFIX', ''), \
                patch.object(llm, '_SQL_LLM_BASE_URL', 'https://example.invalid/v1'), \
                patch.object(llm, '_SQL_LLM_MIN_INTERVAL', 0), patch.object(llm, '_SQL_LLM_MAX_RETRIES', 0), \
                patch('agent.async_llm_transport.arecord_llm_usage', new=AsyncMock()) as usage:
            async with async_resource_scope() as resources:
                await resources.http_client('agent-llm-upstream:sqlsearch', transport=httpx.MockTransport(upstream))
                with patch.object(llm, '_SQL_LLM_API_KEY', 'qa-first'):
                    first = await llm.acreate_chat_model('qa', 'sqlsearch')
                with patch.object(llm, '_SQL_LLM_API_KEY', 'qa-second'):
                    second = await llm.acreate_chat_model('qa', 'sqlsearch')
                self.assertIs(first.http_async_client, second.http_async_client)
                self.assertEqual((await first.ainvoke('first')).content, 'ok')
                self.assertEqual((await second.ainvoke('second')).content, 'ok')
                self.assertEqual(usage.await_count, 2)
                self.assertEqual(llm_gate._state('sqlsearch').inflight, 0)
            self.assertTrue(first.http_async_client.is_closed)
        self.assertEqual(seen, [('Bearer qa-first', None, '/v1/chat/completions'),
                                ('Bearer qa-second', None, '/v1/chat/completions')])

    async def test_lifespan_closes_unconsumed_stream_before_database(self):
        closed = []

        class Body(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b'data: {"usage":{"total_tokens":3}}\n\n'

            async def aclose(self):
                closed.append('upstream')

        def upstream(request):
            self.assertEqual(request.url.path, '/chat/completions/V2')
            self.assertEqual(request.headers['connection'], 'close')
            return httpx.Response(200, headers={'content-type': 'text/event-stream'}, stream=Body())

        class Database:
            async def aclose(self):
                closed.append('database')

        async def usage(*_args):
            closed.append('usage')

        with patch('agent.async_llm_transport.arecord_llm_usage', side_effect=usage) as record:
            async with async_resource_scope() as resources:
                source = await resources.http_client('agent-test-upstream', transport=httpx.MockTransport(upstream))
                transport = GatedAsyncTransport(source, namespace='qa-agent', rewrite_v2=True, force_close=True,
                                                gate_parameters=lambda _: (0, 1))
                client = await resources.http_client('agent-test', transport=transport)
                resources.database = Database()
                request = client.build_request('POST', 'https://example.invalid/chat/completions', json={'stream': True, 'model': 'qa'})
                await client.send(request, stream=True)
                self.assertEqual(llm_gate._state('qa-agent').inflight, 1)
            self.assertEqual(llm_gate._state('qa-agent').inflight, 0)
            record.assert_awaited_once_with('qa', None, False)
        self.assertEqual(closed, ['upstream', 'usage', 'database'])

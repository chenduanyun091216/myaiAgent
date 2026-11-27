"""Timing instrumentation must preserve response, cache and gate semantics."""
import asyncio
import unittest
from unittest.mock import AsyncMock, Mock, patch

import httpx

from client.llm_client import LLMClient


class LLMClientPerformanceTest(unittest.TestCase):
    def client(self):
        client = LLMClient.__new__(LLMClient)
        client.base_url = 'https://example.test'
        client.endpoint = '/chat'
        client.api_key = 'unused'
        client.model = 'test'
        client.temperature = 0
        client.top_p = 1
        client.timeout = 5
        client._cache_service = Mock()
        return client

    def test_sync_sql_ai_metrics_separate_queue_gateway_and_usage_cost(self):
        client = self.client()
        clock = [0.0]
        data = {'choices': [{'message': {'content': 'SELECT 1'}}]}

        def advance(seconds):
            clock[0] += seconds

        def post(*args, **kwargs):
            advance(.15)
            response = Mock()
            response.json.return_value = data
            return response

        with patch('client.llm_client.time.monotonic', side_effect=lambda: clock[0]), \
             patch('client.llm_client.wait_for_llm_slot', side_effect=lambda: advance(.02)), \
             patch('client.llm_client._http_session.post', side_effect=post), \
             patch('client.llm_client.mark_llm_slot_done') as done, \
             patch('client.llm_client._schedule_llm_usage', side_effect=lambda *args: advance(.03)), \
             patch('client.llm_client.logger.info') as log:
            result = client.chat(
                [{'role': 'user', 'content': 'private question'}],
                namecode='database_workbench_ai_sql', include_timings=True,
            )
        self.assertEqual(result['data'], data)
        done.assert_called_once()
        self.assertEqual(result['timings']['queue_ms'], 20)
        self.assertEqual(result['timings']['http_ms'], 150)
        self.assertEqual(result['timings']['usage_ms'], 30)
        self.assertEqual(result['timings']['total_ms'], 200)
        metrics = log.call_args.args[1]
        self.assertEqual(metrics['queue_ms'], 20)
        self.assertEqual(metrics['gateway_ms'], 150)
        self.assertEqual(metrics['usage_record_ms'], 30)
        self.assertEqual(metrics['total_ms'], 200)
        self.assertNotIn('private question', str(log.call_args))

    def test_timings_include_completed_usage_and_token_counts(self):
        client = self.client()
        data = {'choices': [{'message': {'content': '{"value":0}'}}],
                'usage': {'prompt_tokens': 10, 'completion_tokens': 4, 'total_tokens': 14}}
        transport = AsyncMock()
        transport.__aenter__.return_value = transport
        transport.post.return_value = httpx.Response(200, json=data, request=httpx.Request('POST', 'https://example.test/chat'))
        with patch('client.llm_client.httpx.AsyncClient', return_value=transport), patch(
            'client.llm_client.wait_for_llm_slot_async', new_callable=AsyncMock
        ) as wait, patch('client.llm_client.mark_llm_slot_done') as done, patch(
            'client.llm_client.arecord_llm_usage'
        ) as usage:
            result = asyncio.run(client.achat([{'role': 'user', 'content': 'extract'}]))
        self.assertEqual(result['data'], data)
        wait.assert_awaited_once()
        done.assert_called_once()
        usage.assert_called_once_with('test', data, True, None)
        metrics = result['timings']
        self.assertEqual(metrics['completion_tokens'], 4)
        self.assertFalse(metrics['from_cache'])
        for key in ('queue_ms', 'http_ms', 'usage_ms', 'total_ms'):
            self.assertGreaterEqual(metrics[key], 0)
        self.assertGreaterEqual(metrics['total_ms'], metrics['usage_ms'])

    def test_cache_hit_skips_network_gate_and_usage_transaction(self):
        client = self.client()
        client._cache_service.aget_cache = AsyncMock(return_value={'response_data': {'usage': {'total_tokens': 14}}})
        with patch('client.llm_client.httpx.AsyncClient') as transport, patch(
            'client.llm_client.wait_for_llm_slot_async', new_callable=AsyncMock
        ) as wait, patch('client.llm_client.arecord_llm_usage') as usage:
            result = asyncio.run(client.achat([], use_cache=True))
        self.assertTrue(result['timings']['from_cache'])
        self.assertEqual(result['timings']['http_ms'], 0)
        self.assertEqual(result['timings']['usage_ms'], 0)
        self.assertEqual(result['timings']['total_tokens'], 14)
        transport.assert_not_called()
        wait.assert_not_awaited()
        usage.assert_not_called()

    def test_network_failure_still_releases_gate_and_records_failure(self):
        client = self.client()
        transport = AsyncMock()
        transport.__aenter__.return_value = transport
        transport.post.side_effect = httpx.ReadTimeout('timeout')
        with patch('client.llm_client.httpx.AsyncClient', return_value=transport), patch(
            'client.llm_client.wait_for_llm_slot_async', new_callable=AsyncMock
        ), patch('client.llm_client.mark_llm_slot_done') as done, patch(
            'client.llm_client.arecord_llm_usage'
        ) as usage:
            result = asyncio.run(client.achat([]))
        self.assertFalse(result['success'])
        self.assertGreaterEqual(result['timings']['http_ms'], 0)
        self.assertGreaterEqual(result['timings']['usage_ms'], 0)
        done.assert_called_once()
        usage.assert_called_once_with('test', None, False, None)

    def test_transient_service_busy_response_is_retried(self):
        client = self.client()
        transport = AsyncMock()
        transport.__aenter__.return_value = transport
        request = httpx.Request('POST', 'https://example.test/chat')
        response = httpx.Response(200, json={'choices': [{'message': {'content': 'ok'}}]}, request=request)
        busy = httpx.Response(503, json={'error': 'busy'}, request=request)
        transport.post.side_effect = [busy, response]
        with patch('client.llm_client.httpx.AsyncClient', return_value=transport), patch(
            'client.llm_client.wait_for_llm_slot_async', new_callable=AsyncMock
        ), patch('client.llm_client.mark_llm_slot_done'), patch(
            'client.llm_client.arecord_llm_usage'
        ), patch('client.llm_client.config.LLM_REQUEST_MAX_RETRIES', 1), patch(
            'client.llm_client.config.LLM_REQUEST_BACKOFF_BASE', 0
        ):
            result = asyncio.run(client.achat([{'role': 'user', 'content': 'hello'}]))

        self.assertTrue(result['success'])
        self.assertEqual(transport.post.await_count, 2)

    def test_nonstream_total_timeout_stops_response_heartbeats(self):
        class Heartbeats(httpx.AsyncByteStream):
            closed = False

            async def __aiter__(self):
                while True:
                    yield b' '
                    await asyncio.sleep(.005)

            async def aclose(self):
                self.closed = True

        client = self.client()
        client.timeout = .05
        stream = Heartbeats()
        original_client = httpx.AsyncClient
        transport = httpx.MockTransport(lambda request: httpx.Response(200, stream=stream, request=request))
        with patch('client.llm_client.httpx.AsyncClient', side_effect=lambda **kwargs: original_client(transport=transport, **kwargs)), patch(
            'client.llm_client.wait_for_llm_slot_async', new_callable=AsyncMock
        ), patch('client.llm_client.mark_llm_slot_done'), patch('client.llm_client.arecord_llm_usage'):
            result = asyncio.run(client.achat([]))

        self.assertFalse(result['success'])
        self.assertIn('超时', result['error'])
        self.assertTrue(stream.closed)

    def test_exhausted_service_busy_error_keeps_upstream_status(self):
        client = self.client()
        transport = AsyncMock()
        transport.__aenter__.return_value = transport
        request = httpx.Request('POST', 'https://example.test/chat')
        transport.post.return_value = httpx.Response(503, json={'error': 'busy'}, request=request)
        with patch('client.llm_client.httpx.AsyncClient', return_value=transport), patch(
            'client.llm_client.wait_for_llm_slot_async', new_callable=AsyncMock
        ), patch('client.llm_client.mark_llm_slot_done'), patch(
            'client.llm_client.arecord_llm_usage'
        ), patch('client.llm_client.config.LLM_REQUEST_MAX_RETRIES', 0):
            result = asyncio.run(client.achat([]))

        self.assertFalse(result['success'])
        self.assertIn('HTTP 503', result['error'])

    def test_queue_timeout_does_not_release_a_slot_that_was_not_acquired(self):
        client = self.client()
        with patch('client.llm_client.wait_for_llm_slot_async', new_callable=AsyncMock, side_effect=TimeoutError), patch(
            'client.llm_client.httpx.AsyncClient'
        ) as transport, patch('client.llm_client.mark_llm_slot_done') as done, patch(
            'client.llm_client.arecord_llm_usage'
        ) as usage:
            result = asyncio.run(client.achat([]))
        self.assertFalse(result['success'])
        self.assertIn('排队超时', result['error'])
        self.assertGreaterEqual(result['timings']['queue_ms'], 0)
        transport.assert_not_called()
        done.assert_not_called()
        usage.assert_not_called()


if __name__ == '__main__':
    unittest.main()

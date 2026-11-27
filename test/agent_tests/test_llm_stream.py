import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import client.llm_client as llm_client


def test_astream_passes_tool_schema_and_preserves_tool_call_fragments():
    from unittest.mock import patch
    import httpx
    schema = [{'type': 'function', 'function': {'name': 'calculate', 'parameters': {'type': 'object'}}}]
    fragment = {'index': 0, 'id': 'call_1', 'type': 'function', 'function': {'name': 'calculate', 'arguments': '{'}}

    def respond(request):
        payload = json.loads(request.content)
        assert payload['tools'] == schema
        assert payload['tool_choice'] == 'auto'
        data = {'choices': [{'delta': {'tool_calls': [fragment]}}]}
        return httpx.Response(200, text='data: '+json.dumps(data)+'\n\ndata: [DONE]\n\n')

    original_client = httpx.AsyncClient
    transport = httpx.MockTransport(respond)

    async def wait_slot():
        pass

    async def collect():
        client = llm_client.LLMClient('https://example.test', 'unused', 'test')
        return [event async for event in client.astream([], tools=schema)]

    with patch.object(llm_client.httpx, 'AsyncClient', side_effect=lambda **kwargs: original_client(transport=transport, **kwargs)), patch.object(
        llm_client, 'wait_for_llm_slot_async', wait_slot
    ), patch.object(llm_client, 'mark_llm_slot_done'), patch.object(llm_client, 'arecord_llm_usage'):
        assert asyncio.run(collect()) == [{'type': 'tool_calls', 'tool_calls': [fragment]}, {'type': 'done'}]


class _Response:
    status_code = 200

    def raise_for_status(self):
        pass

    async def aiter_lines(self):
        for line in (
            'data: {"choices":[{"delta":{"content":"你"}}]}', '',
            'data: {"choices":[{"delta":{"content":"你好"}}]}', '',
            'data: {"choices":[{"delta":{"content":"你好！"}}]}', '',
            'data: [DONE]', '',
        ):
            yield line


class _Stream:
    async def __aenter__(self):
        return _Response()

    async def __aexit__(self, *_args):
        pass


class _Client:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        pass

    def stream(self, *_args, **_kwargs):
        return _Stream()


def test_astream_normalizes_cumulative_frames_to_deltas():
    client = llm_client.LLMClient('https://example.test', 'key', 'model')
    original_client = llm_client.httpx.AsyncClient
    original_wait = llm_client.wait_for_llm_slot_async
    original_done = llm_client.mark_llm_slot_done
    original_record = llm_client.arecord_llm_usage
    llm_client.httpx.AsyncClient = lambda **_kwargs: _Client()
    async def wait_slot():
        pass
    llm_client.wait_for_llm_slot_async = wait_slot
    llm_client.mark_llm_slot_done = lambda: None
    async def record(*_args, **_kwargs):
        pass
    llm_client.arecord_llm_usage = record
    try:
        async def collect():
            return [chunk async for chunk in client.astream([{'role': 'user', 'content': '你好'}])]

        from unittest.mock import patch
        with patch.object(llm_client.config, 'LLM_STREAM_CUMULATIVE', True):
            chunks = asyncio.run(collect())
        assert chunks == [
            {'type': 'text', 'content': '你'},
            {'type': 'text', 'content': '好'},
            {'type': 'text', 'content': '！'},
            {'type': 'done'},
        ]
    finally:
        llm_client.httpx.AsyncClient = original_client
        llm_client.wait_for_llm_slot_async = original_wait
        llm_client.mark_llm_slot_done = original_done
        llm_client.arecord_llm_usage = original_record


def test_astream_done_does_not_wait_for_upstream_connection_close():
    from unittest.mock import patch
    import httpx
    closed = []
    class Bytes(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'data: [DONE]\n\n'
            await asyncio.sleep(10)
        async def aclose(self):
            closed.append(True)
    original_client = httpx.AsyncClient
    transport = httpx.MockTransport(lambda request: httpx.Response(200, stream=Bytes()))
    async def wait_slot():
        pass
    async def collect():
        return [chunk async for chunk in llm_client.LLMClient('https://example.test', 'unused', 'test').astream([])]
    with patch.object(llm_client.httpx, 'AsyncClient', side_effect=lambda **kwargs: original_client(transport=transport, **kwargs)), patch.object(llm_client, 'wait_for_llm_slot_async', wait_slot), patch.object(llm_client, 'mark_llm_slot_done'), patch.object(llm_client, 'arecord_llm_usage'):
        async def run():
            return await asyncio.wait_for(collect(), .2)
        assert asyncio.run(run()) == [{'type':'done'}]
        assert closed == [True]


def test_astream_total_timeout_stops_heartbeat_without_answer():
    from unittest.mock import patch
    import time
    import httpx

    class Heartbeats(httpx.AsyncByteStream):
        closed = False

        async def __aiter__(self):
            while True:
                yield b': keep-alive\n\n'
                await asyncio.sleep(.005)

        async def aclose(self):
            self.closed = True

    stream = Heartbeats()
    original_client = httpx.AsyncClient
    transport = httpx.MockTransport(lambda request: httpx.Response(200, stream=stream))
    async def wait_slot():
        pass

    async def collect():
        return [chunk async for chunk in llm_client.LLMClient(
            'https://example.test', 'unused', 'test', timeout=.05,
        ).astream([])]

    with patch.object(llm_client.httpx, 'AsyncClient', side_effect=lambda **kwargs: original_client(transport=transport, **kwargs)), \
            patch.object(llm_client, 'wait_for_llm_slot_async', wait_slot), \
            patch.object(llm_client, 'mark_llm_slot_done'), \
            patch.object(llm_client, 'arecord_llm_usage'):
        started = time.monotonic()
        chunks = asyncio.run(collect())

    assert chunks == [{'type': 'error', 'error': '大模型响应超时，请稍后重试'}]
    assert time.monotonic() - started < .5
    assert stream.closed


def test_astream_retries_transient_service_busy_response():
    from unittest.mock import patch
    import httpx

    attempts = []
    def respond(request):
        attempts.append(request)
        if len(attempts) == 1:
            return httpx.Response(503, json={'error': 'busy'}, request=request)
        return httpx.Response(200, content=b'data: [DONE]\n\n', request=request)

    original_client = httpx.AsyncClient
    transport = httpx.MockTransport(respond)
    async def wait_slot():
        pass

    async def collect():
        return [chunk async for chunk in llm_client.LLMClient(
            'https://example.test', 'unused', 'test', timeout=1,
        ).astream([])]

    with patch.object(llm_client.httpx, 'AsyncClient', side_effect=lambda **kwargs: original_client(transport=transport, **kwargs)), \
            patch.object(llm_client, 'wait_for_llm_slot_async', wait_slot), \
            patch.object(llm_client, 'mark_llm_slot_done'), \
            patch.object(llm_client, 'arecord_llm_usage'), \
            patch.object(llm_client.config, 'LLM_REQUEST_MAX_RETRIES', 1), \
            patch.object(llm_client.config, 'LLM_REQUEST_BACKOFF_BASE', 0):
        chunks = asyncio.run(collect())

    assert len(attempts) == 2
    assert chunks == [{'type': 'done'}]


def test_astream_exhausted_service_busy_error_keeps_status():
    from unittest.mock import patch
    import httpx

    transport = httpx.MockTransport(
        lambda request: httpx.Response(503, json={'error': 'busy'}, request=request),
    )
    original_client = httpx.AsyncClient
    async def wait_slot():
        pass

    async def collect():
        return [chunk async for chunk in llm_client.LLMClient(
            'https://example.test', 'unused', 'test', timeout=1,
        ).astream([])]

    with patch.object(llm_client.httpx, 'AsyncClient', side_effect=lambda **kwargs: original_client(transport=transport, **kwargs)), \
            patch.object(llm_client, 'wait_for_llm_slot_async', wait_slot), \
            patch.object(llm_client, 'mark_llm_slot_done'), \
            patch.object(llm_client, 'arecord_llm_usage'), \
            patch.object(llm_client.config, 'LLM_REQUEST_MAX_RETRIES', 0):
        chunks = asyncio.run(collect())

    assert chunks == [{'type': 'error', 'error': '大模型服务繁忙（HTTP 503），已重试，请稍后重试'}]

def test_stream_preserves_repeated_delta_and_rejects_unfinished_eof():
    import httpx
    from unittest.mock import patch, AsyncMock
    from contextlib import asynccontextmanager

    payload = 'data: {"choices":[{"delta":{"content":"1"}}]}\n\n' * 2

    @asynccontextmanager
    async def transport(*args, **kwargs):
        async with httpx.AsyncClient(transport=httpx.MockTransport(
                lambda request: httpx.Response(200, text=payload))) as client:
            yield client

    async def collect():
        model = llm_client.LLMClient('https://example.test', 'unused', 'test')
        return [event async for event in model.astream([])]

    with patch.object(llm_client, 'async_http_client', transport), patch.object(
            llm_client, 'wait_for_llm_slot_async', AsyncMock()), patch.object(
            llm_client, 'mark_llm_slot_done'), patch.object(llm_client, '_finish_async_usage', AsyncMock()):
        events = asyncio.run(collect())
    assert [event['content'] for event in events[:-1]] == ['1', '1']
    assert events[-1]['type'] == 'error'

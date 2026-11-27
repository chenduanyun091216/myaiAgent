import json
import os
import sys
from types import SimpleNamespace

import httpx
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import agent.llm as llm


class _Transport:
    def handle_request(self, request):
        return httpx.Response(
            200,
            stream=httpx.ByteStream(json.dumps({"usage": {"total_tokens": 3}}).encode()),
            request=request,
        )

    def close(self):
        pass


def test_gated_transport_reads_response_before_recording_usage():
    """未读取的 HTTPTransport 响应不能直接调用 json()。"""
    transport = llm._LLMGatedTransport()
    transport._proxy_transports.clear()
    transport._transport = _Transport()
    recorded = []
    original_wait = llm.wait_for_llm_slot
    original_done = llm.mark_llm_slot_done
    original_record = llm.record_llm_usage
    llm.wait_for_llm_slot = lambda *args: None
    llm.mark_llm_slot_done = lambda *args: None
    llm.record_llm_usage = lambda *args: recorded.append(args)
    try:
        request = httpx.Request("POST", "https://example.test/v1/chat/completions", json={"model": "test"})
        response = transport.handle_request(request)
        assert response.json() == {"usage": {"total_tokens": 3}}
        assert recorded == [("test", {"usage": {"total_tokens": 3}}, True)]
    finally:
        llm.wait_for_llm_slot = original_wait
        llm.mark_llm_slot_done = original_done
        llm.record_llm_usage = original_record


def test_gated_transport_uses_configured_https_proxy_unless_host_is_bypassed():
    with patch.object(llm, 'getproxies', return_value={'https': 'http://proxy.example:8080'}), patch.object(
        llm, 'proxy_bypass', return_value=False,
    ):
        transport = llm._LLMGatedTransport()
        request = httpx.Request('POST', 'https://api.deepseek.com/v1/chat/completions')
        assert transport._transport_for_request(request) is transport._proxy_transports['https']
        transport.close()

    with patch.object(llm, 'getproxies', return_value={'https': 'http://proxy.example:8080'}), patch.object(
        llm, 'proxy_bypass', return_value=True,
    ):
        transport = llm._LLMGatedTransport()
        request = httpx.Request('POST', 'https://api.deepseek.com/v1/chat/completions')
        assert transport._transport_for_request(request) is transport._transport
        transport.close()


def test_create_chat_model_applies_llm_connect_timeout_to_custom_httpx_transport():
    captured = {}

    class FakeChatOpenAI:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    with patch.dict(sys.modules, {'langchain_openai': SimpleNamespace(ChatOpenAI=FakeChatOpenAI)}), patch.object(
        llm.config, 'LLM_TIMEOUT', 300,
    ), patch.object(llm.config, 'LLM_CONNECT_TIMEOUT', 10):
        llm.create_chat_model('test-model')

    assert isinstance(captured['timeout'], httpx.Timeout)
    assert captured['timeout'].connect == 10
    assert captured['timeout'].read == 300
    captured['http_client'].close()


def test_gated_transport_stream_is_lazy_and_holds_gate_until_closed():
    ready = False
    closed = []

    class Stream(httpx.SyncByteStream):
        def __iter__(self):
            assert ready, "流式请求返回前不能预读回答"
            yield b'data: {"choices":[{"delta":{"content":"hello"}}]}\n\n'
            yield b'data: {"usage":{"total_'
            yield b'tokens":3}}\n\ndata: [DONE]\n\n'

        def close(self):
            closed.append(True)

    with patch.object(llm, 'wait_for_llm_slot'), patch.object(llm, 'mark_llm_slot_done') as done, patch.object(
        llm, '_schedule_llm_usage'
    ) as record:
        transport = llm._LLMGatedTransport()
        request = httpx.Request('POST', 'https://example.test/chat/completions', json={'model': 'test', 'stream': True})
        with patch.object(transport, '_transport_for_request') as upstream:
            upstream.return_value.handle_request.return_value = httpx.Response(200, headers={'content-type': 'text/event-stream'}, stream=Stream(), request=request)
            response = transport.handle_request(request)
        assert not response.is_stream_consumed
        done.assert_not_called()
        record.assert_not_called()
        ready = True
        assert b'hello' in b''.join(response.iter_bytes())
        response.close()
        assert len(closed) == 1
        done.assert_called_once_with('default')
        record.assert_called_once_with('test', {'usage': {'total_tokens': 3}}, True)
        transport.close()


def test_gated_transport_early_close_and_read_failure_release_gate_once():
    class Stream(httpx.SyncByteStream):
        def __iter__(self):
            raise httpx.ReadError('断流')
            yield b''

    for consume in (False, True):
        with patch.object(llm, 'wait_for_llm_slot'), patch.object(llm, 'mark_llm_slot_done') as done, patch.object(
            llm, '_schedule_llm_usage'
        ) as record:
            transport = llm._LLMGatedTransport()
            request = httpx.Request('POST', 'https://example.test/chat/completions', json={'model': 'test', 'stream': True})
            with patch.object(transport, '_transport_for_request') as upstream:
                upstream.return_value.handle_request.return_value = httpx.Response(200, headers={'content-type': 'text/event-stream'}, stream=Stream(), request=request)
                response = transport.handle_request(request)
            if consume:
                try:
                    response.read()
                except httpx.ReadError:
                    pass
                else:
                    raise AssertionError('必须保留上游读错误')
            response.close()
            done.assert_called_once_with('default')
            record.assert_called_once_with('test', None, False)
            transport.close()

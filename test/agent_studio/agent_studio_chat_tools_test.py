import json

from unittest.mock import Mock, patch

from agent.agent_studio.runtime import AgentRuntimeError, run_agent
from client.llm_client import LLMClient


def test_chat_client_sends_tools_only_when_enabled():
    client = LLMClient.__new__(LLMClient)
    client.base_url, client.endpoint, client.api_key = "https://example.test", "/chat", "unused"
    client.model, client.temperature, client.top_p, client.timeout = "test", 0, 1, 5
    response = Mock()
    response.json.return_value = {"choices": [{"message": {"content": "完成"}}]}
    schema = [{"type": "function", "function": {"name": "calculate", "parameters": {"type": "object"}}}]
    with patch("client.llm_client._http_session.post", return_value=response) as post, patch(
        "client.llm_client.wait_for_llm_slot"
    ), patch("client.llm_client.mark_llm_slot_done"), patch("client.llm_client._schedule_llm_usage"):
        client.chat([], tools=schema, max_tokens=2048)
        assert post.call_args.kwargs['json']['max_tokens'] == 2048
        assert post.call_args.kwargs["json"]["tools"] == schema
        assert post.call_args.kwargs["json"]["tool_choice"] == "auto"
        client.chat([])
        assert "tools" not in post.call_args.kwargs["json"]
        assert "tool_choice" not in post.call_args.kwargs["json"]
        assert "max_tokens" not in post.call_args.kwargs['json']


def test_chat_executes_selected_tool_and_returns_result_to_model():
    calls = []

    class Client:
        async def achat(self, messages, **kwargs):
            assert "tools" not in kwargs and "tool_choice" not in kwargs
            assert all(set(item) == {"role", "content"} for item in messages)
            calls.append((list(messages), kwargs))
            message = {"content": "结果是 5"} if len(calls) > 1 else {
                "content": None, "tool_calls": [{"id": "call_1", "type": "function",
                "function": {"name": "calculate", "arguments": '{"expression":"2+3"}'}}]}
            if "tool_calls" in message:
                message = {"content": json.dumps({"tool_calls": message["tool_calls"]})}
            return {"success": True, "data": {"choices": [{"message": message}]}}

    with patch("agent.agent_studio.runtime.get_llm_client", return_value=Client()):
        result = run_agent({"runtime_engine": "chat", "tools": ["calculate"]}, "计算2+3")
    assert result["answer"] == "结果是 5"
    assert result["trace"][0]["tool"] == "calculate"
    assert json.loads(calls[1][0][-1]["content"]) == {"tool_call_id": "call_1", "output": "5"}
    assert '"name":"calculate"' in calls[0][0][0]["content"]
    assert "通常只有用户明确要求" in calls[0][0][0]["content"]
    assert "默认直接回答" in calls[0][0][0]["content"]


def test_chat_rejects_unselected_tool():
    class Client:
        async def achat(self, **kwargs):
            return {"success": True, "data": {"choices": [{"message": {
                "tool_calls": [{"id": "x", "type": "function", "function": {
                    "name": "read_my_file", "arguments": "{}"}}]}}]}}

    with patch("agent.agent_studio.runtime.get_llm_client", return_value=Client()):
        try:
            run_agent({"runtime_engine": "chat", "tools": ["calculate"]}, "测试")
        except AgentRuntimeError:
            pass
        else:
            raise AssertionError("未授权工具必须拒绝")


def test_chat_with_tools_can_answer_without_executing_any_tool():
    events = []

    class Client:
        async def astream(self, **kwargs):
            yield {"type": "text", "content": "你"}
            assert not events
            yield {"type": "text", "content": "好"}

    with patch("agent.agent_studio.runtime.get_llm_client", return_value=Client()):
        result = run_agent({"runtime_engine": "chat", "tools": ["calculate"]}, "你好", on_event=events.append)
    assert result == {"answer": "你好", "trace": []}
    assert events == [{"type": "delta", "content": "你"}, {"type": "delta", "content": "好"}]


def test_chat_stream_assembles_tool_arguments_then_streams_final_answer():
    events = []

    class Client:
        calls = 0

        async def astream(self, messages):
            self.calls += 1
            assert '"name":"calculate"' in messages[0]['content']
            if self.calls == 1:
                command = json.dumps({"tool_calls": [{"id": "call_1", "type": "function",
                    "function": {"name": "calculate", "arguments": '{"expression":"2+3"}'}}]})
                yield {"type": "text", "content": command[:25]}
                yield {"type": "text", "content": command[25:]}
                assert not any(event['type'] == 'trace' for event in events)
            else:
                assert json.loads(messages[-1]['content']) == {'tool_call_id': 'call_1', 'output': '5'}
                yield {'type': 'text', 'content': '结果是 '}
                yield {'type': 'text', 'content': '5'}

    with patch('agent.agent_studio.runtime.get_llm_client', return_value=Client()):
        result = run_agent({'runtime_engine': 'chat', 'tools': ['calculate']}, '计算2+3', on_event=events.append)
    assert result['answer'] == '结果是 5'
    assert result['trace'][0]['status'] == 'completed'
    assert [event['content'] for event in events if event['type'] == 'delta'] == ['结果是 ', '5']


def test_chat_stream_rejects_incomplete_operation_json():
    class Client:
        async def astream(self, **kwargs):
            yield {'type': 'text', 'content': '{"tool_calls": ['}

    with patch('agent.agent_studio.runtime.get_llm_client', return_value=Client()):
        try:
            run_agent({'runtime_engine': 'chat', 'tools': ['calculate']}, '计算', on_event=lambda event: None)
        except AgentRuntimeError as exc:
            assert not exc.trace, '参数尚未收齐时不得执行工具'
        else:
            raise AssertionError('断流必须失败')


def test_chat_tool_loop_is_bounded():
    class Client:
        calls = 0

        async def achat(self, **kwargs):
            self.calls += 1
            return {"success": True, "data": {"choices": [{"message": {"content": json.dumps({"tool_calls": [{
                "id": str(self.calls), "type": "function", "function": {
                    "name": "calculate", "arguments": '{"expression":"1+1"}'}}]})}}]}}

    client = Client()
    with patch("agent.agent_studio.runtime.get_llm_client", return_value=client):
        try:
            run_agent({"runtime_engine": "chat", "tools": ["calculate"]}, "计算")
        except AgentRuntimeError as exc:
            assert "上限" in str(exc)
            assert len(exc.trace) == 17
        else:
            raise AssertionError("必须限制调用轮数")
    assert client.calls == 18


def test_chat_rejects_duplicate_tool_ids_before_executing_batch():
    class Client:
        async def achat(self, **kwargs):
            call = {"id": "same", "type": "function", "function": {"name": "calculate", "arguments": '{"expression":"1+1"}'}}
            return {"success": True, "data": {"choices": [{"message": {"content": json.dumps({"tool_calls": [call, call]})}}]}}

    with patch("agent.agent_studio.runtime.get_llm_client", return_value=Client()):
        try:
            run_agent({"runtime_engine": "chat", "tools": ["calculate"]}, "计算")
        except AgentRuntimeError as exc:
            assert "重复" in str(exc) and not exc.trace
        else:
            raise AssertionError("重复 ID 不应执行工具")


def test_chat_mode_executes_current_datetime_tool_when_selected():
    import re
    calls = []

    class Client:
        async def achat(self, messages, **kwargs):
            calls.append((list(messages), kwargs))
            if len(calls) == 1:
                message = {"content": None, "tool_calls": [{"id": "clock_1", "type": "function", "function": {
                    "name": "current_datetime", "arguments": "{}"}}]}
            else:
                message = {"content": f"当前时间：{messages[-1]['content']}"}
            if "tool_calls" in message:
                message = {"content": json.dumps({"tool_calls": message["tool_calls"]})}
            return {"success": True, "data": {"choices": [{"message": message}]}}

    with patch("agent.agent_studio.runtime.get_llm_client", return_value=Client()):
        result = run_agent({"runtime_engine": "chat", "tools": ["current_datetime"]}, "现在几点")

    assert result["trace"][0]["tool"] == "current_datetime"
    tool_output = calls[1][0][-1]["content"]
    assert re.search(r"\d{4}-\d{2}-\d{2}", tool_output)
    assert re.search(r"[+-]\d{2}:\d{2}", tool_output)
    assert "当前时间：" in result["answer"]

import asyncio
import json
import threading
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, AIMessageChunk

from agent.agent_studio.runtime import AgentRuntimeError, run_agent
from views.agent_studio_view import _agent_run_events
from views import agent_studio_view


def test_chat_trial_stream_preserves_whitespace_and_emits_before_completion():
    events = []

    class Client:
        async def astream(self, messages):
            assert messages[-1]["content"] == "你好"
            yield {"type": "text", "content": "你好"}
            assert events == [{"type": "delta", "content": "你好"}]
            yield {"type": "text", "content": " 世界\n"}
            yield {"type": "done"}

    with patch("agent.agent_studio.runtime.get_llm_client", return_value=Client()):
        result = run_agent({"runtime_engine": "chat"}, "你好", on_event=events.append)
    assert result["answer"] == "你好 世界"
    assert events[-1]["content"] == " 世界\n"


def test_agent_trial_stream_resets_intermediate_answer_and_keeps_final_trace():
    events = []

    class Graph:
        async def astream(self, inputs, config, stream_mode):
            assert stream_mode == ["messages", "updates"]
            assert config["recursion_limit"] == 18
            yield "messages", (AIMessageChunk(content="准备查询", id="first"), {})
            yield "messages", (AIMessageChunk(content="最终", id="last"), {})
            yield "messages", (AIMessageChunk(content=" 回答", id="last"), {})
            yield "updates", {"model": {"messages": [AIMessage(content="最终 回答")]}}

    with patch("agent.agent_studio.runtime.create_chat_model", return_value=object()), patch(
        "agent.agent_studio.runtime.create_agent", return_value=Graph()
    ):
        result = run_agent({"runtime_engine": "agent"}, "你好", on_event=events.append)
    assert result == {"answer": "最终 回答", "trace": []}
    assert [e["content"] for e in events if e["type"] == "replace"] == ["", ""]
    assert [e["content"] for e in events if e["type"] == "delta"] == ["准备查询", "最终", " 回答"]


def test_chat_trial_stream_reports_upstream_failure():
    class Client:
        async def astream(self, messages):
            yield {"type": "text", "content": "部分回答"}
            yield {"type": "error", "error": "upstream failed"}

    with patch("agent.agent_studio.runtime.get_llm_client", return_value=Client()):
        try:
            run_agent({"runtime_engine": "chat"}, "你好", on_event=lambda event: None)
        except AgentRuntimeError:
            pass
        else:
            raise AssertionError("流中失败不能标为成功")


def test_chat_tools_streams_text_before_model_finishes_and_hides_tool_request():
    events = []

    class Client:
        async def astream(self, messages):
            if messages[-1]["role"] == "user" and messages[-1]["content"] == "计算":
                yield {"type": "text", "content": ' {"tool_'}
                yield {"type": "text", "content": 'calls":[{"id":"one","type":"function",'
                       '"function":{"name":"calculate","arguments":"{\\"expression\\":\\"1+1\\"}"}}]}'}
                assert not events
                return
            assert [event["trace"][-1]["status"] for event in events] == ["running", "completed"]
            yield {"type": "text", "content": "\n"}
            yield {"type": "text", "content": "结果"}
            assert [event["content"] for event in events[-2:]] == ["\n", "结果"]
            yield {"type": "text", "content": " 是 2"}

    with patch("agent.agent_studio.runtime.get_llm_client", return_value=Client()):
        result = run_agent({"runtime_engine": "chat", "tools": ["calculate"]}, "计算", on_event=events.append)
    assert result["answer"] == "结果 是 2"
    assert [event["type"] for event in events] == ["trace", "trace", "delta", "delta", "delta"]


def test_chat_tools_preserves_ordinary_json_answers():
    events = []

    class Client:
        async def astream(self, messages):
            yield {"type": "text", "content": '{"result":'}
            assert not events
            yield {"type": "text", "content": "2}"}

    with patch("agent.agent_studio.runtime.get_llm_client", return_value=Client()):
        result = run_agent({"runtime_engine": "chat", "tools": ["calculate"]}, "输出 JSON", on_event=events.append)
    assert result["answer"] == '{"result":2}'
    assert "".join(event["content"] for event in events) == result["answer"]


def test_chat_tools_does_not_show_a_protocol_object_after_prose():
    events = []

    class Client:
        async def astream(self, messages):
            yield {"type": "text", "content": '准备查询\n{"tool_'}
            assert [event["content"] for event in events] == ["准备查询\n"]
            yield {"type": "text", "content": 'calls":[{"id":"one"}]}'}

    with patch("agent.agent_studio.runtime.get_llm_client", return_value=Client()):
        try:
            run_agent({"runtime_engine": "chat", "tools": ["calculate"]}, "计算", on_event=events.append)
        except AgentRuntimeError as exc:
            assert str(exc) == "模型工具调用格式无效"
        else:
            raise AssertionError("混合工具协议的消息不能作为回答")
    assert [event["content"] for event in events] == ["准备查询\n"]


def test_native_agent_reports_tools_while_running():
    events = []

    class Graph:
        async def astream(self, inputs, config, stream_mode):
            callback = config["callbacks"][0]
            callback.on_tool_start({"name": "calculate"}, "1+1", run_id="one")
            assert events[-1]["trace"][-1]["status"] == "running"
            yield "messages", (AIMessageChunk(content="工具内模型输出", id="nested"), {"langgraph_node": "tools"})
            callback.on_tool_end("2", run_id="one")
            yield "messages", (AIMessageChunk(content="结果是2", id="final"), {"langgraph_node": "model"})
            yield "updates", {"model": {"messages": [AIMessage(content="结果是2")]}}

    with patch("agent.agent_studio.runtime.create_chat_model", return_value=object()), patch(
        "agent.agent_studio.runtime.create_agent", return_value=Graph(),
    ):
        result = run_agent({"runtime_engine": "agent"}, "计算", on_event=events.append)
    assert result["answer"] == "结果是2"
    assert [event["trace"][-1]["status"] for event in events if event["type"] == "trace"] == ["running", "completed"]
    assert [event["content"] for event in events if event["type"] == "delta"] == ["结果是2"]


def test_trial_sse_delivers_deltas_and_terminal_result():
    class Service:
        def get_agent(self, agent_id):
            return {"id": agent_id, "agent_type": "dialogue"}

        def run(self, agent_id, question, user, on_event):
            on_event({"type": "delta", "content": "你好"})
            return {"answer": "你好", "trace": [], "files": [{"filename": "demo.txt"}]}

    async def collect():
        return [json.loads(frame[6:]) async for frame in _agent_run_events(Service(), 1, "你好", {"username": "alice"})]

    events = asyncio.run(collect())
    assert [event["type"] for event in events] == ["delta", "complete"]
    assert events[-1]["answer"] == "你好"
    assert events[-1]["files"][0]["filename"] == "demo.txt"


def test_trial_stream_route_authentication_and_errors():
    app = FastAPI()
    app.include_router(agent_studio_view.agent_studio_router)

    class Service:
        def get_agent(self, agent_id):
            return {"id": agent_id, "agent_type": "dialogue"}

        def run(self, agent_id, question, user, on_event):
            on_event({"type": "delta", "content": "部分回答"})
            raise ValueError("测试失败")

    with patch.object(agent_studio_view, "_current_user", return_value=None):
        response = TestClient(app).post("/jxai/apijson/manager/agent-studio/agents/1/run", json={"question": "你好", "stream": True})
        assert response.status_code == 401
    with patch.object(agent_studio_view, "_current_user", return_value={"username": "alice"}), patch.object(
        agent_studio_view, "_service", return_value=Service()
    ):
        response = TestClient(app).post("/jxai/apijson/manager/agent-studio/agents/1/run", json={"question": "你好", "stream": True})
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-accel-buffering"] == "no"
    events = [json.loads(frame[6:]) for frame in response.text.strip().split("\n\n")]
    assert [event["type"] for event in events] == ["delta", "error"]
    assert events[-1]["message"] == "测试失败"


def test_trial_openapi_documents_streaming_and_json_compatibility():
    from fastapi.openapi.models import OpenAPI
    from utils.openapi_docs import install_openapi_details

    app = FastAPI()
    app.include_router(agent_studio_view.agent_studio_router)
    install_openapi_details(app)
    schema = app.openapi()
    OpenAPI.model_validate(schema)
    operation = schema['paths']['/jxai/apijson/manager/agent-studio/agents/{agent_id}/run']['post']
    properties = operation['requestBody']['content']['application/json']['schema']['properties']
    assert properties['stream']['type'] == 'boolean'
    assert properties['history']['type'] == 'array'
    assert {'application/json', 'text/event-stream'}.issubset(operation['responses']['200']['content'])


def test_trial_sse_backpressure_does_not_drop_answer_chunks():
    class Service:
        def get_agent(self, agent_id):
            return {"id": agent_id, "agent_type": "dialogue"}

        def run(self, agent_id, question, user, on_event):
            for i in range(300):
                on_event({"type": "delta", "content": str(i)})
            return {"answer": "完成"}

    async def collect():
        return [json.loads(frame[6:]) async for frame in _agent_run_events(Service(), 1, "你好", {})]

    events = asyncio.run(collect())
    assert [event["content"] for event in events[:-1]] == [str(i) for i in range(300)]
    assert events[-1]["type"] == "complete"


def test_trial_sse_disconnect_allows_worker_bookkeeping_to_finish():
    finished = threading.Event()

    class Service:
        def get_agent(self, agent_id):
            return {"id": agent_id, "agent_type": "dialogue"}

        def run(self, agent_id, question, user, on_event):
            for i in range(300):
                on_event({"type": "delta", "content": str(i)})
            finished.set()
            return {"answer": "完成"}

    async def disconnect():
        stream = _agent_run_events(Service(), 1, "你好", {})
        assert '"type": "delta"' in await anext(stream)
        await stream.aclose()
        assert await asyncio.to_thread(finished.wait, 2)
        await asyncio.gather(*list(agent_studio_view._work_message_tasks))

    asyncio.run(disconnect())


def test_chat_agent_sse_delivers_deltas_and_history():
    class Service:
        def run_chat_agent(self, question, runtime_engine, history, user, tools, collections, on_event=None):
            assert runtime_engine == "agent"
            assert history == [{"role": "user", "content": "上一句"}]
            assert tools == ["calculate"]
            assert collections == ["handbook"]
            on_event({"type": "delta", "content": "你好"})
            return {"answer": "你好", "trace": [], "runtime_engine": "agent", "duration_ms": 12, "run_id": "run"}

    async def collect():
        return [json.loads(frame[6:]) async for frame in agent_studio_view._chat_agent_events(
            Service(), "你好", "agent", [{"role": "user", "content": "上一句"}],
            {"username": "alice"}, ["calculate"], ["handbook"])]

    events = asyncio.run(collect())
    assert [event["type"] for event in events] == ["delta", "complete"]
    assert events[-1]["answer"] == "你好"


def test_chat_agent_stream_route_emits_sse():
    app = FastAPI()
    app.include_router(agent_studio_view.agent_studio_router)

    class Service:
        def run_chat_agent(self, question, runtime_engine, history, user, tools, collections, on_event=None):
            on_event({"type": "delta", "content": "流式"})
            return {"answer": "流式回答", "trace": [], "runtime_engine": "chat", "duration_ms": 8, "run_id": "run"}

    with patch.object(agent_studio_view, "_current_user", return_value={"username": "alice"}), patch.object(
        agent_studio_view, "_service", return_value=Service()
    ):
        response = TestClient(app).post(
            "/jxai/apijson/manager/agent-studio/chat-agent/run",
            json={"question": "你好", "stream": True, "history": []},
        )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-accel-buffering"] == "no"
    assert '"type": "delta"' in response.text
    assert '"type": "complete"' in response.text

import json
import threading
from unittest import TestCase
from unittest.mock import patch

import httpx
from langchain_core.messages import AIMessage

from agent import llm
from agent.agent_studio import work_runtime
from agent.agent_studio.work_runtime import WorkAgentRuntimeError, build_work_agent_tools, run_work_agent
from client.async_resources import current_resources
from test.agent_studio.agent_studio_work_recursion_test import WorkspaceModel


def call(name, identifier, **args):
    return {"name": name, "id": identifier, "args": args}


def execute(responses, files, question="整理工作区"):
    with patch("agent.agent_studio.work_runtime.create_chat_model", return_value=WorkspaceModel(responses=responses)):
        return run_work_agent({"runtime_engine": "agent"}, [{"role": "user", "content": question}], files)


def test_truncated_final_discards_provisional_workspace_changes():
    files = {}
    with TestCase().assertRaisesRegex(WorkAgentRuntimeError, "截断"):
        execute([
            AIMessage(content="", tool_calls=[call("write_file", "write", path="note.txt", content="body")]),
            AIMessage(content="已保", response_metadata={"finish_reason": "length"}),
        ], files)
    assert files == {}


def test_complete_batch_is_validated_before_starting_any_file_operation():
    files = {}
    with TestCase().assertRaisesRegex(WorkAgentRuntimeError, "工具调用"):
        execute([AIMessage(content="", tool_calls=[
            call("write_file", "write", path="note.txt", content="body"),
            call("write_file", "invalid", path="other.txt"),
        ]), AIMessage(content="完成")], files)
    assert files == {}


def test_native_work_applies_dependent_tools_in_model_order():
    files = {"note.txt": {"content": b"old text"}}
    result = execute([
        AIMessage(content="", tool_calls=[
            call("read_file", "read", path="note.txt"),
            call("replace_text", "edit", path="note.txt", old_text="old", new_text="new"),
            call("move_file", "move", path="note.txt", destination="moved.txt"),
        ]),
        AIMessage(content="已修改并移动文件。"),
    ], files)
    assert [event["tool"] for event in result["trace"]] == ["read_file", "replace_text", "move_file"]
    assert files["moved.txt"]["content"] == b"new text"


def test_native_tool_read_output_is_valid_json_and_pages_long_lines():
    tools = {tool.name: tool for tool in build_work_agent_tools({"large.txt": {"content": b'"' * 40000}})}
    first = json.loads(tools["read_file"].invoke({"path": "large.txt"}))
    assert first["next_start_char"] > 0
    pages = [first]
    while pages[-1]["next_start_char"] is not None:
        pages.append(json.loads(tools["read_file"].invoke({
            "path": "large.txt", "start_char": pages[-1]["next_start_char"],
        })))
    assert "".join(page["content"] for page in pages) == '"' * 40000


def test_native_work_cannot_replace_existing_content_without_reading_it():
    files = {"note.txt": {"content": b"original"}}
    result = execute([
        AIMessage(content="", tool_calls=[call("write_file", "write", path="note.txt", content="replacement")]),
        AIMessage(content="文件未改动。"),
    ], files)
    assert result["trace"][0]["status"] == "failed"
    assert files["note.txt"]["content"] == b"original"


def test_stopping_during_first_operation_discards_batch_and_skips_later_calls():
    stop = threading.Event()
    files = {}
    model = WorkspaceModel(responses=[AIMessage(content="", tool_calls=[
        call("write_file", "first", path="first.txt", content="one"),
        call("write_file", "later", path="later.txt", content="two"),
    ])])
    run_tool = work_runtime._run_tool

    def run_then_stop(*args):
        result = run_tool(*args)
        stop.set()
        return result

    with patch.object(work_runtime, "create_chat_model", return_value=model), patch.object(
        work_runtime, "_run_tool", side_effect=run_then_stop,
    ) as run, TestCase().assertRaises(work_runtime.WorkAgentCancelled):
        run_work_agent({}, [{"role": "user", "content": "生成两个文件"}], files, cancel_event=stop)

    assert run.call_count == 1 and files == {}


def test_native_work_gateway_routes_and_round_trips_tool_results():
    requests = []

    def upstream(request):
        payload = json.loads(request.content)
        requests.append(payload)
        assert request.url.path == "/lmp-cloud-ias-server/api/llm/chat/completions/V2"
        assert request.url.host == "workspace.example.invalid"
        assert request.headers["Authorization"] == "test-workspace-key"
        assert payload["model"] == "workspace-model"
        if len(requests) == 1:
            message = {"role": "assistant", "content": None, "tool_calls": [{
                "id": "write", "type": "function", "function": {
                    "name": "write_file", "arguments": '{"path":"note.txt","content":"合成数据"}',
                },
            }]}
            finish = "tool_calls"
        else:
            assert payload["messages"][-1]["tool_call_id"] == "write"
            assert json.loads(payload["messages"][-1]["content"])["status"] == "written"
            message = {"role": "assistant", "content": "已写入 note.txt。"}
            finish = "stop"
        return httpx.Response(200, json={
            "id": "synthetic", "object": "chat.completion", "model": "workspace-model",
            "choices": [{"index": 0, "message": message, "finish_reason": finish}],
        })

    async def mock_upstream(model_name, **kwargs):
        await current_resources().http_client("agent-llm-upstream:default", transport=httpx.MockTransport(upstream))
        return await llm.acreate_chat_model(model_name, **kwargs)

    with patch.multiple(llm, ENV="production", _SQL_LLM_BASE_URL="https://sql.example.invalid/v1",
                        _SQL_LLM_API_KEY="test-sql-key", _SQL_LLM_MODEL="sql-model", _SQL_LLM_USE_V2="0"), patch.multiple(
        llm.config, LLM_BASE_URL="https://workspace.example.invalid", LLM_API_KEY="test-workspace-key",
        LLM_MODEL="workspace-model", LLM_REQUEST_MAX_RETRIES=0,
    ), patch("agent.agent_studio.work_runtime.create_chat_model", new=mock_upstream), patch(
        "agent.async_llm_transport.record_llm_usage",
    ):
        files = {}
        result = run_work_agent({}, [{"role": "user", "content": "生成 note.txt"}], files)

    assert len(requests) == 2
    assert any(tool["function"]["name"] == "write_file" for tool in requests[0]["tools"])
    assert result["answer"] == "已写入 note.txt。"
    assert files["note.txt"]["content"] == "合成数据".encode()

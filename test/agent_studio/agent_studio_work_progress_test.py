import json
import asyncio
import threading
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage

from agent.agent_studio.work_runtime import WorkProgressTrace, run_work_agent
from test.agent_studio.agent_studio_work_recursion_test import WorkspaceModel
from views import agent_studio_view


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_workspace_progress_reports_model_and_file_activity_without_contents():
    model = WorkspaceModel(responses=[
        AIMessage(content="", tool_calls=[{
            "name": "write_file", "args": {"path": "demo.txt", "content": "private contents"}, "id": "write",
        }]),
        AIMessage(content="完成"),
    ])
    progress = []
    with patch("agent.agent_studio.work_runtime.create_chat_model", return_value=model):
        result = run_work_agent({}, [], {}, on_progress=progress.append)
    assert result["answer"] == "完成"
    assert any(item["stage"] == "model" for item in progress)
    assert any(item.get("tool") == "write_file" and item.get("path") == "demo.txt" for item in progress)
    assert "private contents" not in json.dumps(progress)
    assert any(item["stage"] == "context" and item["engine"] == "agent" for item in progress)
    assert any(item["stage"] == "model" and item["status"] == "completed" and "elapsed_ms" in item for item in progress)
    assert any(item.get("tool") == "write_file" and item.get("bytes") == len(b"private contents") and item.get("provisional") for item in progress)
    assert next(item for item in progress if item["stage"] == "context")["history_messages"] == 0


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_agent_model_progress_reports_message_text_size_without_contents():
    progress = []
    trace = WorkProgressTrace(on_progress=progress.append)
    trace.on_chat_model_start({}, [[HumanMessage(content="private prompt")]], run_id="llm-1")
    assert progress == [{"stage": "model", "status": "running", "call": 1, "input_chars": len("private prompt")}]
    assert "private prompt" not in json.dumps(progress)


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_workspace_tool_errors_are_not_reported_as_completed():
    model = WorkspaceModel(responses=[
        AIMessage(content="", tool_calls=[{
            "name": "read_file", "args": {"path": "missing.txt"}, "id": "read",
        }]),
        AIMessage(content="文件不存在"),
    ])
    progress = []
    with patch("agent.agent_studio.work_runtime.create_chat_model", return_value=model):
        run_work_agent({}, [], {}, on_progress=progress.append)
    tool_events = [event for event in progress if event.get("tool") == "read_file"]
    assert [event["status"] for event in tool_events] == ["running", "failed"]
    assert all(event["path"] == "missing.txt" for event in tool_events)


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_workspace_sse_reports_progress_then_final_result():
    class Service:
        def send_work_message(self, agent_id, conversation_id, content, user, on_progress=None, cancel_event=None):
            assert content == "创建文件" and user["username"] == "alice"
            assert cancel_event is not None
            on_progress({"stage": "tool", "tool": "write_file", "path": "demo.txt", "status": "running"})
            return {"message": {"content": "完成"}, "files": []}

    app = FastAPI()
    app.include_router(agent_studio_view.agent_studio_router)
    with patch.object(agent_studio_view, "_current_user", return_value={"username": "alice"}), patch.object(
        agent_studio_view, "_service", return_value=Service(),
    ):
        response = TestClient(app).post(
            "/jxai/apijson/manager/agent-studio/agents/1/conversations/test/messages",
            json={"content": "创建文件", "stream": True},
        )
    assert response.headers["content-type"].startswith("text/event-stream")
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    assert events[0]["type"] == "progress"
    assert events[-1]["type"] == "complete"
    assert events[-1]["message"]["content"] == "完成"


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_workspace_sse_errors_do_not_claim_completion():
    class Service:
        def send_work_message(self, *args, **kwargs):
            raise agent_studio_view.AgentStudioPermissionError("无权访问")

    app = FastAPI()
    app.include_router(agent_studio_view.agent_studio_router)
    with patch.object(agent_studio_view, "_current_user", return_value={"username": "alice"}), patch.object(
        agent_studio_view, "_service", return_value=Service(),
    ):
        response = TestClient(app).post(
            "/jxai/apijson/manager/agent-studio/agents/1/conversations/test/messages",
            json={"content": "创建文件", "stream": True},
        )
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    assert events[-1] == {"type": "error", "message": "无权访问"}
    assert not any(item["type"] == "complete" for item in events)


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_workspace_wait_idle_route_uses_authenticated_service():
    class Service:
        def wait_for_workspace_idle(self, agent_id, user, timeout):
            assert agent_id == 1 and user["username"] == "alice"
            assert timeout == 3
            return {"idle": False, "revision": ""}

    app = FastAPI()
    app.include_router(agent_studio_view.agent_studio_router)
    with patch.object(agent_studio_view, "_current_user", return_value={"username": "alice"}), patch.object(
        agent_studio_view, "_service", return_value=Service(),
    ):
        response = TestClient(app).post(
            "/jxai/apijson/manager/agent-studio/agents/1/workspace/wait-idle",
            json={"timeout": 3},
        )
    assert response.status_code == 200
    assert response.json() == {"success": True, "idle": False, "revision": ""}


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_workspace_progress_arrives_before_task_finishes():
    release = threading.Event()

    class Service:
        def send_work_message(self, *args, on_progress=None, cancel_event=None):
            on_progress({"stage": "tool", "tool": "read_file", "path": "demo.txt"})
            assert release.wait(timeout=5), "progress must be consumed while work is running"
            return {"message": {"content": "完成"}, "files": []}

    async def consume():
        stream = agent_studio_view._work_message_events(Service(), 1, "test", "读取文件", {})
        try:
            assert '"stage": "preparing"' in await anext(stream)
            assert '"path": "demo.txt"' in await anext(stream)
            release.set()
            assert '"type": "complete"' in await anext(stream)
        finally:
            release.set()
            await stream.aclose()

    asyncio.run(consume())


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_disconnect_finishes_existing_task_without_replaying_it():
    release = threading.Event()
    calls = []

    class Service:
        def send_work_message(self, *args, on_progress=None, cancel_event=None):
            calls.append("started")
            on_progress({"stage": "saving"})
            assert release.wait(timeout=5)
            calls.append("cancelled" if cancel_event.is_set() else "saved")
            return {"message": {"content": "完成"}, "files": []}

    async def consume():
        stream = agent_studio_view._work_message_events(Service(), 1, "test", "任务", {})
        try:
            await anext(stream)
            await anext(stream)
            task = next(iter(agent_studio_view._work_message_tasks))
            await stream.aclose()
            release.set()
            await task
            await asyncio.sleep(0)
            assert task not in agent_studio_view._work_message_tasks
        finally:
            release.set()
            await stream.aclose()

    asyncio.run(consume())
    assert calls == ["started", "cancelled"]


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_workspace_stream_keeps_response_encryption():
    from test.auth.response_encryption_test import decrypt, KEY
    from utils.response_encryption import ResponseEncryptionMiddleware

    class Service:
        def send_work_message(self, *args, on_progress=None, cancel_event=None):
            return {"message": {"content": "完成"}, "files": []}

    app = FastAPI()
    app.include_router(agent_studio_view.agent_studio_router)
    app.add_middleware(ResponseEncryptionMiddleware)
    with patch.object(agent_studio_view, "_current_user", return_value={"username": "alice"}), patch.object(
        agent_studio_view, "_service", return_value=Service(),
    ), patch("utils.response_encryption.get_app_config", return_value={"cookie_aes_key": KEY}):
        response = TestClient(app).post(
            "/jxai/apijson/manager/agent-studio/agents/1/conversations/test/messages",
            json={"content": "创建文件", "stream": True},
        )
    assert response.headers["X-Data-Encrypted"] == "AES"
    events = [json.loads(decrypt(line[6:])) for line in response.text.splitlines() if line.startswith("data: ")]
    assert events[-1]["type"] == "complete"
    assert events[-1]["message"]["content"] == "完成"


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_workspace_stream_requires_login():
    app = FastAPI()
    app.include_router(agent_studio_view.agent_studio_router)
    with patch.object(agent_studio_view, "_current_user", return_value=None), patch.object(
        agent_studio_view, "_service",
    ) as service:
        response = TestClient(app).post(
            "/jxai/apijson/manager/agent-studio/agents/1/conversations/test/messages",
            json={"content": "创建文件", "stream": True},
        )
    assert response.status_code == 401
    service.assert_not_called()


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_plain_chat_reports_generation_validation_and_file_progress():
    class Client:
        def chat(self, **kwargs):
            return {"success": True, "data": {"choices": [{"message": {"content": json.dumps({
                "answer": "完成", "changes": [{"path": "demo.txt", "content": "private contents"}],
            })}}]}, "usage": {"prompt_tokens": 90, "completion_tokens": 33, "total_tokens": 123}}

    progress = []
    with patch("agent.agent_studio.work_runtime.get_llm_client", return_value=Client()):
        result = run_work_agent({"runtime_engine": "chat"}, [
            {"role": "user", "content": "之前的问题"},
            {"role": "assistant", "content": "之前的答复"},
            {"role": "user", "content": "创建 demo.txt"},
        ], {}, on_progress=progress.append)
    assert result["answer"] == "完成"
    assert progress[0]["stage"] == "context"
    assert progress[0]["history_messages"] == 2
    assert any(item["stage"] == "model" and item["status"] == "completed" and item["response_chars"] > 0 for item in progress)
    model_result = next(item for item in progress if item["stage"] == "model" and item["status"] == "completed")
    assert model_result["input_tokens"] == 90
    assert model_result["output_tokens"] == 33
    assert model_result["total_tokens"] == 123
    assert any(item["stage"] == "plan" and item["operations_count"] == 1 for item in progress)
    assert any(item.get("path") == "demo.txt" and item["status"] == "completed" and item.get("provisional") for item in progress)
    assert progress[-1]["stage"] == "validating" and progress[-1]["status"] == "completed"
    assert progress[-1]["elapsed_ms"] >= 0
    assert result["metrics"]["validation_seconds"] >= 0
    assert result["metrics"]["file_operation_seconds"] >= 0
    assert result["metrics"]["retry_count"] == 0
    assert "private contents" not in json.dumps(progress)


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_chat_retry_explains_discarded_changes_without_exposing_contents():
    from agent.agent_studio.workspace import WorkspaceFiles

    class Client:
        calls = 0

        def chat(self, **kwargs):
            self.calls += 1
            changes = [{"action": "create_directory", "path": "temporary"},
                       {"path": "missing.txt", "content": "private source"}]
            if self.calls == 1:
                changes[1] = {"action": "move_file", "path": "missing.txt", "destination": "target.txt"}
            else:
                changes = [{"path": "done.txt", "content": "private source"}]
            return {"success": True, "data": {"choices": [{"message": {"content": json.dumps({
                "answer": "private answer", "changes": changes,
            })}}]}}

    progress = []
    files = WorkspaceFiles()
    with patch("agent.agent_studio.work_runtime.get_llm_client", return_value=Client()):
        run_work_agent({"runtime_engine": "chat"}, [], files, on_progress=progress.append)
    retry = next(item for item in progress if item["stage"] == "retry")
    assert retry["reason"] == "源文件或文件夹不存在"
    assert retry["next_call"] == 2 and retry["discarded_operations"] == 1
    assert "temporary" not in files.directories
    assert "done.txt" in files
    assert "private source" not in json.dumps(progress)
    assert "private answer" not in json.dumps(progress)


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_invalid_path_objects_never_leak_contents_into_progress_metadata():
    from agent.agent_studio.work_runtime import _operation_details
    details = _operation_details({"path": {"content": "private source"}, "destination": {"content": "private source"}, "content": "private source"})
    assert details["path"] == ""
    assert details["content_chars"] == len("private source")
    assert "private source" not in json.dumps(details)

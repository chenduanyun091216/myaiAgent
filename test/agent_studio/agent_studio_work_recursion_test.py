from unittest.mock import patch
import tempfile

from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage

from agent.agent_studio.work_runtime import WorkAgentRuntimeError, run_work_agent


class WorkspaceModel(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def test_work_agent_completes_more_than_nine_tool_rounds():
    responses = [AIMessage(content="", tool_calls=[{
        "name": "write_file",
        "args": {"path": f"file-{index}.txt", "content": f"content-{index}"},
        "id": f"write-{index}",
    }]) for index in range(12)]
    responses.append(AIMessage(content="已创建 12 个文件。"))
    files = {}
    with patch("agent.agent_studio.work_runtime.create_chat_model", return_value=WorkspaceModel(responses=responses)):
        result = run_work_agent({}, [{"role": "user", "content": "创建 12 个文件"}], files)

    assert result["answer"] == "已创建 12 个文件。"
    assert result["steps"] == 13
    assert len(result["trace"]) == 12
    assert {path: state["content"] for path, state in files.items()} == {
        f"file-{index}.txt": f"content-{index}".encode() for index in range(12)
    }


def test_work_agent_stops_endless_tools_with_actionable_error():
    model = WorkspaceModel(responses=[AIMessage(content="", tool_calls=[{
        "name": "list_files", "args": {}, "id": f"list-{index}",
    }]) for index in range(40)])
    with patch("agent.agent_studio.work_runtime.create_chat_model", return_value=model):
        try:
            run_work_agent({}, [{"role": "user", "content": "检查项目"}], {})
        except WorkAgentRuntimeError as exc:
            assert "执行步数上限" in str(exc)
            assert "拆分任务" in str(exc)
            assert 9 < len(exc.trace) <= 32
            assert all(event["tool"] == "list_files" for event in exc.trace)
        else:
            raise AssertionError("endless tool calls must stop at the execution limit")


def test_step_limit_does_not_persist_intermediate_file_changes():
    from agent.agent_studio import service as service_module
    from test.storage.orm_support import MemoryDatabase

    model = WorkspaceModel(responses=[AIMessage(content="", tool_calls=[{
        "name": "write_file",
        "args": {"path": "README.md", "content": f"unfinished-{index}"},
        "id": f"write-{index}",
    }]) for index in range(40)])
    database = MemoryDatabase()
    try:
        with tempfile.TemporaryDirectory() as workspace_root, patch.object(
            service_module.config, "FILE_STORAGE_DIR", workspace_root,
        ), patch.object(service_module, "_tables_ready", False):
            service = service_module.AgentStudioService(mysql_client=database)
            user = {"username": "alice"}
            agent = service.create_agent({
                "name": "项目助手", "instructions": "修改文件", "agent_type": "work",
                "runtime_engine": "agent", "project_name": "sample-project",
            }, user)
            service.upload_workspace_files(agent["id"], user, [("README.md", b"original")])
            conversation = service.create_work_conversation(agent["id"], user)

            with patch("agent.agent_studio.work_runtime.create_chat_model", return_value=model):
                try:
                    service.send_work_message(agent["id"], conversation["id"], "修改 README.md", user)
                except service_module.AgentStudioError as exc:
                    assert "本轮文件变更未保存" in str(exc)
                else:
                    raise AssertionError("step exhaustion must not be reported as success")

            assert service.get_workspace_file(agent["id"], "README.md", user)["content"] == "original"
            history = service.get_work_conversation(agent["id"], conversation["id"], user)
            assert "执行步数上限" in history["messages"][-1]["content"]
            assert len(history["messages"][-1]["trace"]) == 32
    finally:
        database.storage.engine.dispose()

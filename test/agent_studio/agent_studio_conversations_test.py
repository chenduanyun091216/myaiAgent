from contextlib import contextmanager
from unittest.mock import MagicMock, patch

from sqlalchemy import select

from agent.agent_studio import service as service_module
from test.storage.orm_support import MemoryDatabase


@contextmanager
def history_service():
    database = MemoryDatabase()
    try:
        service = service_module.AgentStudioService(mysql_client=database)
        user = {"username": "alice"}
        with patch("models.manager.config.get_app_config", return_value={}):
            agent = service.create_agent({"name": "项目助手", "instructions": "最小修改", "agent_type": "work", "project_name": "isolated-test"}, user)
        yield service, database, agent["id"], user
    finally:
        database.storage.engine.dispose()


def test_rename_and_delete_only_the_owned_conversation():
    with history_service() as (service, database, agent_id, user):
        first = service.create_work_conversation(agent_id, user)["id"]
        second = service.create_work_conversation(agent_id, user)["id"]
        service._insert_work_message(first, "user", "第一条")
        service._insert_work_message(second, "user", "第二条")
        renamed = service.rename_work_conversation(agent_id, first, "  新名称  ", user)
        assert renamed["title"] == "新名称"
        for operation in (
            lambda: service.rename_work_conversation(agent_id, first, "越权", {"username": "bob", "is_admin": True}),
            lambda: service.delete_work_conversation(agent_id, first, {"username": "bob", "is_admin": True}),
        ):
            try:
                operation()
            except service_module.AgentStudioNotFound:
                pass
            else:
                raise AssertionError("even administrators cannot mutate another user's conversation")
        with patch.object(service, "_workspace_store") as workspace:
            service.delete_work_conversation(agent_id, first, user)
            workspace.assert_not_called()
        assert [item["id"] for item in service.list_work_conversations(agent_id, user)] == [second]
        rows = database.execute_query(select(service_module.StudioMessage_table.c.conversation_id))
        assert [row["conversation_id"] for row in rows] == [second]


def test_pin_state_is_persisted_ordered_and_owner_scoped():
    with history_service() as (service, _, agent_id, user):
        first = service.create_work_conversation(agent_id, user)["id"]
        second = service.create_work_conversation(agent_id, user)["id"]
        assert service.pin_work_conversation(agent_id, first, True, user)["is_pinned"] is True
        assert [item["id"] for item in service.list_work_conversations(agent_id, user)] == [first, second]
        assert service.pin_work_conversation(agent_id, first, True, user)["is_pinned"] is True
        assert service.pin_work_conversation(agent_id, first, False, user)["is_pinned"] is False
        for pinned in (1, "true", None):
            try:
                service.pin_work_conversation(agent_id, first, pinned, user)
            except ValueError:
                pass
            else:
                raise AssertionError("only boolean pin states are accepted")
        try:
            service.pin_work_conversation(agent_id, first, True, {"username": "bob", "is_admin": True})
        except service_module.AgentStudioNotFound:
            pass
        else:
            raise AssertionError("administrators cannot pin another user's conversation")


def test_rename_rejects_invalid_names_and_accepts_unchanged_name():
    with history_service() as (service, _, agent_id, user):
        conversation_id = service.create_work_conversation(agent_id, user)["id"]
        for title in (None, {}, " ", "x" * 161):
            try:
                service.rename_work_conversation(agent_id, conversation_id, title, user)
            except ValueError:
                pass
            else:
                raise AssertionError("invalid title must be rejected")
        assert service.rename_work_conversation(agent_id, conversation_id, "新对话", user)["title"] == "新对话"


def test_work_conversation_messages_include_stable_ids_for_local_progress_restore():
    with history_service() as (service, database, agent_id, user):
        conversation_id = service.create_work_conversation(agent_id, user)["id"]
        service._insert_work_message(conversation_id, "user", "任务")
        service._insert_work_message(conversation_id, "assistant", "已完成", [{"type": "metrics", "elapsed_seconds": 1.2}])

        messages = service.get_work_conversation(agent_id, conversation_id, user)["messages"]

        assert [message["role"] for message in messages] == ["user", "assistant"]
        assert all(message["id"] for message in messages)
        assert messages[0]["id"] != messages[1]["id"]
        assert messages[1]["metrics"]["elapsed_seconds"] == 1.2


def test_delete_rolls_back_if_message_cleanup_fails():
    with history_service() as (service, database, agent_id, user):
        conversation_id = service.create_work_conversation(agent_id, user)["id"]
        service._insert_work_message(conversation_id, "user", "保留这条消息")
        execute = database.execute_update

        def fail_message_delete(statement, params=None):
            if str(statement).startswith("DELETE FROM jxai_agent_studio_message"):
                database.last_error = RuntimeError("isolated failure")
                return 0
            return execute(statement, params)

        with patch.object(database, "execute_update", side_effect=fail_message_delete):
            try:
                service.delete_work_conversation(agent_id, conversation_id, user)
            except service_module.AgentStudioError:
                pass
            else:
                raise AssertionError("cleanup failure must roll back the deletion")
        assert service.get_work_conversation(agent_id, conversation_id, user)["messages"][0]["content"] == "保留这条消息"


def test_task_completion_preserves_a_renamed_conversation():
    with history_service() as (service, _, agent_id, user):
        conversation_id = service.create_work_conversation(agent_id, user)["id"]
        store = MagicMock()
        store.describe.return_value = {"revision": "initial"}

        def run(*args, **kwargs):
            service.rename_work_conversation(agent_id, conversation_id, "手动名称", user)
            return {"answer": "完成", "trace": []}

        with patch.object(service, "_workspace_store", return_value=store), patch.object(
            service, "_workspace_rows", return_value=[],
        ), patch.object(service, "list_workspace_files", return_value=[]), patch.object(service_module, "run_work_agent", side_effect=run):
            service.send_work_message(agent_id, conversation_id, "测试任务", user)
        assert service.list_work_conversations(agent_id, user)[0]["title"] == "手动名称"


def test_deleted_running_conversation_cannot_save_files_or_orphan_messages():
    with history_service() as (service, database, agent_id, user):
        conversation_id = service.create_work_conversation(agent_id, user)["id"]
        store = MagicMock()
        store.describe.return_value = {"revision": "initial"}

        def run(*args, **kwargs):
            service.delete_work_conversation(agent_id, conversation_id, user)
            return {"answer": "完成", "trace": []}

        with patch.object(service, "_workspace_store", return_value=store), patch.object(
            service, "_workspace_rows", return_value=[],
        ), patch.object(service_module, "run_work_agent", side_effect=run):
            try:
                service.send_work_message(agent_id, conversation_id, "测试任务", user)
            except service_module.AgentStudioNotFound:
                pass
            else:
                raise AssertionError("deleted conversations must not save task results")
        store.save.assert_not_called()
        assert database.execute_query(select(service_module.StudioMessage_table.c.id)) == []


def test_conversation_apis_require_login_and_preserve_error_statuses():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from views import agent_studio_view

    app = FastAPI()
    app.include_router(agent_studio_view.agent_studio_router)
    service = MagicMock()
    url = "/jxai/apijson/manager/agent-studio/agents/1/conversations/example"
    with patch.object(agent_studio_view, "_current_user", return_value=None), patch.object(agent_studio_view, "_service", return_value=service):
        for action, payload in (("rename", {"title": "名称"}), ("delete", {}), ("pin", {"is_pinned": True})):
            assert TestClient(app).post(url + "/" + action, json=payload).status_code == 401
    service.rename_work_conversation.assert_not_called()
    service.delete_work_conversation.assert_not_called()
    service.pin_work_conversation.assert_not_called()
    with patch.object(agent_studio_view, "_current_user", return_value={"username": "alice"}), patch.object(agent_studio_view, "_service", return_value=service):
        service.rename_work_conversation.return_value = {"id": "example", "title": "名称"}
        response = TestClient(app).post(url + "/rename", json={"title": "名称"})
        assert response.status_code == 200 and response.json()["conversation"]["title"] == "名称"
        service.delete_work_conversation.return_value = {"conversation_id": "example"}
        assert TestClient(app).post(url + "/delete", json={}).json()["conversation_id"] == "example"
        service.pin_work_conversation.return_value = {"conversation_id": "example", "is_pinned": True}
        response = TestClient(app).post(url + "/pin", json={"is_pinned": True})
        assert response.status_code == 200 and response.json()["is_pinned"] is True
        service.pin_work_conversation.side_effect = ValueError("置顶状态无效")
        assert TestClient(app).post(url + "/pin", json={"is_pinned": 1}).status_code == 400
        service.delete_work_conversation.side_effect = service_module.AgentStudioNotFound("工作对话不存在")
        assert TestClient(app).post(url + "/delete", json={}).status_code == 404
        service.rename_work_conversation.side_effect = ValueError("无效名称")
        assert TestClient(app).post(url + "/rename", json={"title": ""}).status_code == 400

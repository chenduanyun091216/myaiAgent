from test.storage.statements import record_statement
import asyncio
from unittest.mock import patch

from agent.agent_studio import service as agent_service_module
from agent.agent_studio.service import AgentStudioService
from config import config
from views import chromadb_view, file_view, manager_view, scheduler_view, session_view, template_view, workflow_view
from views import data_tasks_view as data_tasks
from utils import manager_auth


class JsonRequest:
    cookies = {config.MANAGER_COOKIE_NAME: "signed-session"}
    headers = {}
    client = None

    def __init__(self, body=None):
        self.body = body or {}

    async def json(self):
        return self.body


def test_manager_session_list_uses_signed_user_not_request_name_code():
    class SessionService:
        def get_user_sessions(self, username):
            assert username == "alice"
            return [{"session_id": "alice-session"}]

    with patch.object(session_view, "_manager_chat_user_async", return_value=({"username": "alice"}, None)), patch.object(
        session_view, "_session_service", return_value=SessionService()
    ):
        result = asyncio.run(session_view.session_list_by_user(JsonRequest({"name_code": "bob"})))

    assert result["name_code"] == "alice"
    assert result["sessions"] == [{"session_id": "alice-session"}]


def test_manager_session_get_rejects_another_users_history():
    class SessionService:
        def owns_session(self, username, session_id):
            assert (username, session_id) == ("alice", "bob-session")
            return False

        def message_count(self, session_id):
            assert session_id == "bob-session"
            return 2

        def get_history(self, _session_id):
            raise AssertionError("foreign history must never be read")

    with patch.object(session_view, "_manager_chat_user_async", return_value=({"username": "alice"}, None)), patch.object(
        session_view, "_session_service", return_value=SessionService()
    ):
        result = asyncio.run(session_view.session_get(JsonRequest({"session_id": "bob-session"})))

    assert result.status_code == 403


def test_manager_chat_claims_new_history_before_persisting_messages():
    bound = []

    class SessionService:
        def owns_session(self, _username, _session_id):
            return False

        def message_count(self, _session_id):
            return 0

        def bind_user_session(self, username, session_id, session_name):
            bound.append((username, session_id, session_name))
            return True

        def get_history(self, _session_id):
            return []

        def save_message(self, *_args, **_kwargs):
            return False

    with patch.object(session_view, "_manager_chat_user_async", return_value=({"username": "alice"}, None)), patch.object(
        session_view, "_session_service", return_value=SessionService()
    ):
        try:
            asyncio.run(session_view.session_chat(JsonRequest({"session_id": "new-session", "content": "hello"})))
        except session_view.ServiceUnavailableException:
            pass
        else:
            raise AssertionError("failed message storage should stop chat processing")

    assert bound == [("alice", "new-session", "")]


def test_dynamic_chat_configuration_is_admin_only():
    with patch.object(session_view, "_manager_chat_user_async", return_value=({"username": "alice", "is_admin": False}, None)), patch.object(
        session_view.chat_router, "update_chat_config", side_effect=AssertionError("non-admin update")
    ):
        result = asyncio.run(session_view.chat_config_get_or_update(JsonRequest({"rag_top_k": 5})))

    assert result.status_code == 403


def test_moved_query_permission_keeps_legacy_mapping_out_of_data_workbench():
    legacy_tools_user = {
        'username': 'alice', 'status': 'approved', 'is_admin': False,
        'allowed_menus': ['dashboard', 'common-tools'],
    }
    legacy_query_user = {
        'username': 'bob', 'status': 'approved', 'is_admin': False,
        'allowed_menus': ['dashboard', 'common-tools:database'],
    }
    workbench_user = {
        'username': 'carol', 'status': 'approved', 'is_admin': False,
        'allowed_menus': ['dashboard', 'common-tools:database-workbench'],
    }
    legacy_data_user = {
        'username': 'dave', 'status': 'approved', 'is_admin': False,
        'allowed_menus': ['dashboard', 'data-distribution'],
    }

    assert manager_auth.manager_user_has_permission(legacy_tools_user, 'common-tools:aes')
    assert manager_auth.manager_user_has_permission(legacy_tools_user, 'data-distribution:query')
    assert not manager_auth.manager_user_has_permission(legacy_tools_user, 'data-distribution:database-workbench')
    assert manager_auth.manager_user_has_permission(legacy_query_user, 'data-distribution:query')
    assert not manager_auth.manager_user_has_permission(legacy_query_user, 'data-distribution:database-workbench')
    assert manager_auth.manager_user_has_permission(legacy_data_user, 'data-distribution:query')
    assert not manager_auth.manager_user_has_permission(legacy_data_user, 'data-distribution:database-workbench')
    assert not manager_auth.manager_user_has_permission(workbench_user, 'data-distribution:query')


def test_disabled_manager_cookie_is_rejected_by_manager_and_vector_boundaries():
    class UserService:
        def get_user(self, username):
            assert username == "alice"
            return {"username": "alice", "status": "disabled", "is_admin": False}

    with patch.object(manager_auth, "parse_manager_session_claims", return_value=("alice", "session-1")), patch(
        "models.manager.users.ManagerUserService", return_value=UserService()
    ):
        assert manager_auth.approved_manager_user(JsonRequest()) is None

    from fastapi import HTTPException

    with patch.object(chromadb_view, "_manager_user", return_value=None):
        try:
            chromadb_view._manager_cookie_guard(JsonRequest())
        except HTTPException as exc:
            assert exc.status_code == 401
        else:
            raise AssertionError("disabled manager cookie must not fall through to the business API")


def test_new_manager_login_session_replaces_the_previous_session():
    class UserService:
        def get_user(self, username):
            assert username == "alice"
            return {"username": "alice", "status": "approved", "active_session_id": "session-2"}

    with patch.object(manager_auth, "_manager_session_claims", return_value=(("alice", "session-1"), None)), patch(
        "models.manager.users.ManagerUserService", return_value=UserService()
    ):
        assert manager_auth.approved_manager_user(JsonRequest()) is None

    with patch.object(manager_auth, "parse_manager_session_claims", return_value=("alice", "session-2")), patch(
        "models.manager.users.ManagerUserService", return_value=UserService()
    ):
        assert manager_auth.approved_manager_user(JsonRequest())["username"] == "alice"


def test_manager_session_status_preserves_complete_user_context():
    class UserService:
        def get_user(self, username):
            assert username == "alice"
            return {"username": username, "status": "approved", "active_session_id": "session-1",
                    "is_admin": True, "avatar_preset": "portrait_02", "full_name": "Alice"}

    with patch.object(manager_auth, "_manager_session_claims", return_value=(("alice", "session-1"), None)), patch(
        "models.manager.users.ManagerUserService", return_value=UserService()
    ):
        user, claims, error = manager_auth.manager_session_status("cookie")

    assert user["username"] == "alice"
    assert user["is_admin"] is True
    assert user["avatar_preset"] == "portrait_02"
    assert user["full_name"] == "Alice"
    assert claims == ("alice", "session-1")
    assert error is None


def test_manager_login_runs_credentials_and_database_work_off_the_event_loop():
    import json
    import threading

    event_loop_thread = threading.get_ident()
    worker_threads = []
    user = {"username": "alice", "status": "approved", "is_admin": False}

    class UserService:
        async def aauthenticate_login(self, username, password):
            from utils.async_boundary import run_sync_complete
            return await run_sync_complete(self.authenticate_login, username, password)

        async def aset_active_session(self, username, session_id):
            from utils.async_boundary import run_sync_complete
            return await run_sync_complete(self.set_active_session, username, session_id)

        def authenticate_login(self, username, password):
            worker_threads.append(threading.get_ident())
            assert (username, password) == ("alice", "secret")
            return user, 'ok', None

        def set_active_session(self, username, session_id):
            worker_threads.append(threading.get_ident())
            assert username == "alice" and session_id
            return True

        def public_user(self, value):
            return {"username": value["username"]}

    def decrypt(_credentials):
        worker_threads.append(threading.get_ident())
        return {"username": "alice", "password": "secret"}

    with patch.object(manager_view, "decrypt_manager_credentials", side_effect=decrypt), patch.object(
        manager_view, "_service", return_value=UserService()
    ), patch.object(manager_view, "_activity_operation", return_value=False) as activity:
        response = asyncio.run(manager_view.manager_login(JsonRequest({"credentials": {}})))

    assert response.status_code == 200
    assert json.loads(response.body)["user"] == {"username": "alice"}
    activity.assert_awaited_once_with("record_login_and_check_daily", user, None)
    assert len(worker_threads) == 3
    assert all(thread_id != event_loop_thread for thread_id in worker_threads)


def test_manager_register_runs_credentials_and_database_work_off_the_event_loop():
    import threading

    event_loop_thread = threading.get_ident()
    worker_threads = []

    class UserService:
        def register(self, username, password, full_name, organization, reason):
            worker_threads.append(threading.get_ident())
            assert (username, password) == ("alice", "Secret123!")
            return {"username": username}, None

    def decrypt(_credentials):
        worker_threads.append(threading.get_ident())
        return {"username": "alice", "password": "Secret123!"}

    with patch.object(manager_view, "decrypt_manager_credentials", side_effect=decrypt), patch.object(
        manager_view, "_service", return_value=UserService()
    ):
        response = asyncio.run(manager_view.manager_register(JsonRequest({"credentials": {}})))

    assert response.status_code == 201
    assert len(worker_threads) == 2
    assert all(thread_id != event_loop_thread for thread_id in worker_threads)


def test_data_strategy_lists_are_unfiltered_for_non_admin_users():
    class StrategyService:
        def list_strategies(self, *args):
            assert args == ()
            return [{"id": 1, "created_by": "bob"}]

    with patch.object(data_tasks, "_logged_in_user", return_value={"username": "alice", "is_admin": False}), patch.object(
        data_tasks, "_data_distribution_service", return_value=StrategyService()
    ):
        distribution = data_tasks.manager_data_distribution_strategies(JsonRequest())
    with patch.object(data_tasks, "_logged_in_user", return_value={"username": "alice", "is_admin": False}), patch.object(
        data_tasks, "_data_integration_service", return_value=StrategyService()
    ):
        integration = data_tasks.manager_data_integration_strategies(JsonRequest())

    assert distribution["strategies"][0]["created_by"] == "bob"
    assert integration["strategies"][0]["created_by"] == "bob"


def test_manual_distribution_run_rejects_an_already_running_strategy():
    class StrategyService:
        def get_strategy(self, strategy_id):
            assert strategy_id == 9
            return {"id": 9, "created_by": "alice"}

        def _claim_manual_strategy(self, strategy_id):
            assert strategy_id == 9
            return False

        def run_strategy(self, _strategy_id):
            raise AssertionError("a running strategy must not be started again")

    with patch.object(data_tasks, "_logged_in_user", return_value={"username": "alice"}), patch.object(
        data_tasks, "_data_distribution_service", return_value=StrategyService()
    ), patch.object(data_tasks, "_can_manage_strategy", return_value=True):
        response = data_tasks.manager_data_distribution_strategy_run(JsonRequest(), 9)

    assert response.status_code == 409
    assert "正在执行" in response.body.decode("utf-8")


def test_running_distribution_strategy_can_be_stopped_by_its_owner():
    class StrategyService:
        def get_strategy(self, strategy_id):
            assert strategy_id == 9
            return {"id": 9, "created_by": "alice", "last_run_status": "running"}

        def request_strategy_stop(self, strategy_id):
            assert strategy_id == 9
            return "stopping"

    with patch.object(data_tasks, "_logged_in_user", return_value={"username": "alice"}), patch.object(
        data_tasks, "_data_distribution_service", return_value=StrategyService()
    ):
        response = data_tasks.manager_data_distribution_strategy_stop(JsonRequest(), 9)

    assert response["success"] is True
    assert response["status"] == "stopping"


def test_running_distribution_strategy_cannot_be_edited_or_deleted():
    class StrategyService:
        def get_strategy(self, strategy_id):
            assert strategy_id == 9
            return {"id": 9, "created_by": "alice", "last_run_status": "running"}

        def update_strategy(self, *_args, **_kwargs):
            raise AssertionError("a running strategy must not be updated")

        def delete_strategy(self, *_args):
            raise AssertionError("a running strategy must not be deleted")

    service = StrategyService()
    with patch.object(data_tasks, "_logged_in_user", return_value={"username": "alice"}), patch.object(
        data_tasks, "_data_distribution_service", return_value=service
    ), patch.object(data_tasks, "_can_manage_strategy", return_value=True):
        update = asyncio.run(data_tasks.manager_data_distribution_strategy_update(JsonRequest(), 9))
        delete = data_tasks.manager_data_distribution_strategy_delete(JsonRequest(), 9)

    assert update.status_code == 409
    assert delete.status_code == 409


def test_workflow_list_is_global_and_foreign_definition_is_readable():
    workflow = {"id": 7, "created_by": "bob", "definition": {"nodes": [], "edges": []}}

    class WorkflowService:
        def list_workflows(self, username=None, is_admin=False):
            assert username is None and is_admin is True
            return [{"id": 7, "created_by": "bob"}]

        def get_workflow(self, workflow_id):
            assert workflow_id == 7
            return workflow

    with patch.object(workflow_view, "_current_user", return_value={"username": "alice", "is_admin": False}), patch.object(
        workflow_view, "_service", return_value=WorkflowService()
    ):
        listed = asyncio.run(workflow_view.list_workflows(JsonRequest()))
        detail = asyncio.run(workflow_view.get_workflow(JsonRequest(), 7))

    assert listed["workflows"][0]["created_by"] == "bob"
    assert detail["workflow"]["created_by"] == "bob"


def test_scheduler_list_is_global_and_foreign_task_detail_is_readable():
    class SchedulerService:
        def list_tasks(self, owner=None):
            assert owner is None
            return [{"id": 9, "created_by": "bob"}]

        def summary(self, owner=None):
            assert owner is None
            return {"today_total": 1}

        def get_task(self, task_id):
            return {"id": task_id, "created_by": "bob"}

    user = {"username": "alice", "is_admin": False}
    with patch.object(scheduler_view, "_current_user", return_value=user), patch.object(
        scheduler_view, "_service", return_value=SchedulerService()
    ):
        listed = asyncio.run(scheduler_view.scheduler_tasks(JsonRequest()))
        detail = asyncio.run(scheduler_view.scheduler_task_detail(JsonRequest(), 9))

    assert listed["tasks"][0]["created_by"] == "bob"
    assert detail["task"]["created_by"] == "bob"


def test_file_manager_passes_actual_user_scope():
    captured = []

    class FileService:
        def storage_stats(self, username, is_admin, **_kwargs):
            captured.append((username, is_admin))
            return {"files": [{"file_id": "foreign", "created_by": "bob"}], "total": 1}

    with patch.object(file_view, "_current_user", return_value={"username": "alice", "is_admin": False}), patch.object(
        file_view, "_service", return_value=FileService()
    ):
        result = asyncio.run(file_view.list_files(JsonRequest(), {}))

    assert captured == [("alice", False)]
    assert result["files"][0]["created_by"] == "bob"


def test_agent_studio_list_query_includes_all_owners():
    previous_ready = agent_service_module._tables_ready

    class MySQL:
        last_error = None

        def ensure_table_exists(self, *_models):
            return True

        def execute_query(self, sql, _params=None):
            sql, _params = record_statement(sql, _params)
            assert "FROM jxai_agent_studio WHERE" not in sql
            return [{
                "id": 1, "name": "共享可见助手", "description": "", "instructions": "",
                "model": "", "tools_json": "[]", "collections_json": "[]",
                "created_by": "bob", "runtime_engine": "chat",
            }]

    try:
        agent_service_module._tables_ready = True
        agents = AgentStudioService(mysql_client=MySQL()).list_agents({"username": "alice", "is_admin": False})
    finally:
        agent_service_module._tables_ready = previous_ready

    assert agents[0]["created_by"] == "bob"


def test_template_list_is_visible_and_foreign_template_can_be_updated_but_not_deleted():
    templates = [
        {"identifier": "mine", "created_by": "alice"},
        {"identifier": "theirs", "created_by": "bob"},
    ]

    class TemplateService:
        def list_templates(self):
            return templates

        def get_template_by_identifier(self, identifier):
            return next((item for item in templates if item["identifier"] == identifier), None)

        def update_template(self, identifier, prompt, *_args, **kwargs):
            assert identifier == "theirs"
            assert prompt == "x"
            assert kwargs == {"new_identifier": "theirs", "updated_by": "alice"}

        def delete_template(self, *_args, **_kwargs):
            raise AssertionError("foreign template must not be deleted")

    with patch.object(manager_view, "_logged_in_user", return_value={"username": "alice", "is_admin": False}), patch.object(
        manager_view, "PromptTemplateService", return_value=TemplateService()
    ), patch.object(manager_view, "AsyncPromptTemplateReader", return_value=TemplateService()):
        listed = asyncio.run(manager_view.manager_templates(JsonRequest()))
        updated = asyncio.run(manager_view.manager_template_update(JsonRequest({"identifier": "theirs", "prompt": "x"}), "theirs"))
        deleted = asyncio.run(manager_view.manager_template_delete(JsonRequest(), "theirs"))

    assert [item["identifier"] for item in listed["templates"]] == ["mine", "theirs"]
    assert updated == {"success": True, "updated_by": "alice"}
    assert templates[1]["created_by"] == "bob"
    assert deleted.status_code == 403


def test_template_sync_allows_approved_users_only():
    class TemplateService:
        def sync_to_redis(self):
            return 2

    for admin in (False, True):
        with patch.object(
            template_view, "approved_manager_user", return_value={"status": "approved", "is_admin": admin}
        ), patch.object(template_view, "PromptTemplateService", return_value=TemplateService()):
            assert template_view.sync_templates(JsonRequest())["success"] is True
    for _ in (None, {"status": "pending"}, {"status": "disabled"}):
        with patch.object(
            template_view, "approved_manager_user", return_value=None
        ), patch.object(template_view, "PromptTemplateService", side_effect=AssertionError("unauthorized sync")):
            assert template_view.sync_templates(JsonRequest()).status_code == 401
    with patch.object(template_view, "approved_manager_user", return_value=None):
        assert template_view.sync_templates(JsonRequest()).status_code == 401


def test_non_admin_user_management_is_self_only_and_app_config_is_denied():
    user = {"username": "alice", "status": "approved", "is_admin": False,
            "allowed_menus": ["system:user-list"]}

    class UserService:
        def public_user(self, _user):
            return {"username": "alice"}

        def list_users(self):
            raise AssertionError("non-admin must not list all users")

        def update_user(self, username, *_args):
            assert username == "alice"
            return True

    with patch.object(manager_view, "_current_user", return_value=user), patch.object(
        manager_view, "_service", return_value=UserService()
    ):
        listed = asyncio.run(manager_view.manager_users(JsonRequest(), {}))
        cross_user_edit = asyncio.run(manager_view.manager_user_update(JsonRequest({"full_name": "x"}), "bob"))
        self_edit = asyncio.run(manager_view.manager_user_update(JsonRequest({"full_name": "Alice"}), "alice"))

    assert listed["users"] == [{"username": "alice"}]
    assert cross_user_edit.status_code == 403
    assert self_edit["success"] is True

    with patch.object(manager_view, "_admin_user", return_value=None):
        config_get = asyncio.run(manager_view.manager_app_config(JsonRequest()))
        config_update = asyncio.run(manager_view.manager_app_config_update(JsonRequest({"rag_top_k": 1})))

    assert config_get.status_code == 403
    assert config_update.status_code == 403


def test_user_password_update_requires_confirmation_and_original_password_for_non_admin():
    user = {"username": "alice", "status": "approved", "is_admin": False}

    class UserService:
        def authenticate(self, username, password):
            return {"username": username} if password == "oldpass" else None

        def update_user(self, *args):
            raise AssertionError("密码校验失败时不得写入")

    with patch.object(manager_view, "_current_user", return_value=user), patch.object(
        manager_view, "_service", return_value=UserService()
    ), patch.object(
        manager_view,
        "decrypt_manager_credentials",
        side_effect=[{"username": "alice", "password": "New!River82", "password_confirm": "different"}],
    ):
        mismatch = asyncio.run(manager_view.manager_user_update(JsonRequest({"credentials": {}}), "alice"))
    assert mismatch.status_code == 400

    service = UserService()
    service.update_user = lambda *args: True
    with patch.object(manager_view, "_current_user", return_value=user), patch.object(
        manager_view, "_service", return_value=service
    ), patch.object(
        manager_view,
        "decrypt_manager_credentials",
        side_effect=[{"username": "alice", "password": "New!River82", "password_confirm": "New!River82"}, {"username": "alice", "password": "oldpass"}],
    ):
        updated = asyncio.run(manager_view.manager_user_update(JsonRequest({"credentials": {}, "current_credentials": {}}), "alice"))
    assert updated["success"] is True


def test_admin_password_update_requires_original_password_only_for_self():
    admin = {"username": "admin", "status": "approved", "is_admin": True}
    updated_users = []

    class UserService:
        def authenticate(self, username, password):
            return {"username": username} if password == "oldpass" else None

        def update_user(self, username, *_args):
            updated_users.append(username)
            return True

    service = UserService()
    credentials = {"username": "admin", "password": "New!River82", "password_confirm": "New!River82"}
    with patch.object(manager_view, "_current_user", return_value=admin), patch.object(
        manager_view, "_service", return_value=service
    ), patch.object(manager_view, "decrypt_manager_credentials", return_value=credentials):
        missing_original = asyncio.run(manager_view.manager_user_update(JsonRequest({"credentials": {}}), "admin"))
    assert missing_original.status_code == 400
    assert updated_users == []

    with patch.object(manager_view, "_current_user", return_value=admin), patch.object(
        manager_view, "_service", return_value=service
    ), patch.object(
        manager_view,
        "decrypt_manager_credentials",
        side_effect=[credentials, {"username": "admin", "password": "oldpass"}],
    ):
        self_updated = asyncio.run(
            manager_view.manager_user_update(JsonRequest({"credentials": {}, "current_credentials": {}}), "admin")
        )
    assert self_updated["success"] is True

    other_credentials = {"username": "alice", "password": "New!River82", "password_confirm": "New!River82"}
    with patch.object(manager_view, "_current_user", return_value=admin), patch.object(
        manager_view, "_service", return_value=service
    ), patch.object(manager_view, "decrypt_manager_credentials", return_value=other_credentials):
        other_updated = asyncio.run(manager_view.manager_user_update(JsonRequest({"credentials": {}}), "alice"))
    assert other_updated["success"] is True
    assert updated_users == ["admin", "alice"]


def test_manager_direct_user_creation_is_admin_only_and_creates_approved_user():
    calls = []

    class UserService:
        def create_user(self, *values):
            calls.append(values)
            return {"username": values[0], "status": "approved"}, None

    with patch.object(manager_view, "_admin_user", return_value=None), patch.object(
        manager_view, "_service", side_effect=AssertionError("non-admin must not create users")
    ):
        denied = asyncio.run(manager_view.manager_user_create(JsonRequest({"credentials": {}})))

    assert denied.status_code == 403

    request = JsonRequest({"credentials": {"encrypted": True}, "full_name": "张三", "organization": "电力公司", "application_reason": "管理员添加", "role_id": 2})
    with patch.object(manager_view, "_admin_user", return_value={"username": "admin", "status": "approved", "is_admin": True}), patch.object(
        manager_view, "decrypt_manager_credentials", return_value={"username": "zhangsan", "password": "Good!River82"}
    ), patch.object(manager_view, "_service", return_value=UserService()):
        created = asyncio.run(manager_view.manager_user_create(request))

    assert created.status_code == 201
    assert b'"status":"approved"' in created.body
    assert calls == [("zhangsan", "Good!River82", "张三", "电力公司", "管理员添加", 2)]


def test_manager_user_delete_is_admin_only_and_delegates_to_guarded_service():
    class UserService:
        def delete_user(self, username):
            assert username == "alice"
            return True

    with patch.object(manager_view, "_admin_user", return_value=None), patch.object(
        manager_view, "_service", side_effect=AssertionError("non-admin must not delete users")
    ):
        denied = asyncio.run(manager_view.manager_user_delete(JsonRequest(), "alice"))
    assert denied.status_code == 403

    with patch.object(manager_view, "_admin_user", return_value={"username": "admin", "status": "approved", "is_admin": True}), patch.object(
        manager_view, "_service", return_value=UserService()
    ):
        deleted = asyncio.run(manager_view.manager_user_delete(JsonRequest(), "alice"))
    assert deleted["success"] is True


def test_manager_user_promotion_is_admin_only_and_delegates_to_service():
    class UserService:
        def promote_to_admin(self, username):
            assert username == "alice"
            return True

    with patch.object(manager_view, "_admin_user", return_value=None), patch.object(
        manager_view, "_service", side_effect=AssertionError("non-admin must not promote users")
    ):
        denied = asyncio.run(manager_view.manager_user_action(JsonRequest(), "alice", "promote-admin"))
    assert denied.status_code == 403

    with patch.object(manager_view, "_admin_user", return_value={"username": "admin", "status": "approved", "is_admin": True}), patch.object(
        manager_view, "_service", return_value=UserService()
    ):
        promoted = asyncio.run(manager_view.manager_user_action(JsonRequest(), "alice", "promote-admin"))
    assert promoted["success"] is True


def test_manager_user_demotion_is_admin_only_and_delegates_to_service():
    class UserService:
        def demote_from_admin(self, username):
            assert username == "alice"
            return True

    with patch.object(manager_view, "_admin_user", return_value=None), patch.object(
        manager_view, "_service", side_effect=AssertionError("non-admin must not demote users")
    ):
        denied = asyncio.run(manager_view.manager_user_action(JsonRequest(), "alice", "demote-admin"))
    assert denied.status_code == 403

    with patch.object(manager_view, "_admin_user", return_value={"username": "bdaadm", "status": "approved", "is_admin": True}), patch.object(
        manager_view, "_service", return_value=UserService()
    ):
        demoted = asyncio.run(manager_view.manager_user_action(JsonRequest(), "alice", "demote-admin"))
    assert demoted["success"] is True


def test_shared_template_update_preserves_creator_and_delete_permissions():
    from models.llm.templates import PromptTemplateService
    from test.storage.orm_support import MemoryDatabase

    service = PromptTemplateService()
    service.mysql_client = MemoryDatabase()
    with patch.object(service, "_invalidate_cache"), patch.object(manager_view, "PromptTemplateService", return_value=service):
        service.create_template("shared", "original", created_by="bob")
        with patch.object(manager_view, "_logged_in_user", return_value={"username": "alice", "is_admin": False}):
            updated = asyncio.run(manager_view.manager_template_update(
                JsonRequest({"identifier": "renamed", "prompt": "edited", "model": "test-model",
                             "expected_response_format": "json", "temperature": .5, "top_p": .8}), "shared"
            ))
            assert updated == {"success": True, "updated_by": "alice"}
            saved = service.get_template_by_identifier("renamed")
            assert saved["created_by"] == "bob"
            assert saved["prompt"] == "edited"
            assert saved["model"] == "test-model"
            assert saved["expected_response_format"] == "json"
            assert saved["temperature"] == .5
            assert saved["top_p"] == .8
            assert asyncio.run(manager_view.manager_template_delete(JsonRequest(), "renamed")).status_code == 403
        with patch.object(manager_view, "_logged_in_user", return_value=None):
            assert asyncio.run(manager_view.manager_template_update(JsonRequest(), "renamed")).status_code == 401
            assert asyncio.run(manager_view.manager_template_delete(JsonRequest(), "renamed")).status_code == 401
        with patch.object(manager_view, "_logged_in_user", return_value={"username": "bob", "is_admin": False}):
            assert asyncio.run(manager_view.manager_template_delete(JsonRequest(), "renamed")) == {"success": True}

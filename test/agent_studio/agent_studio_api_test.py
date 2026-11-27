from fastapi import FastAPI
from fastapi.testclient import TestClient
from unittest.mock import patch

from views import agent_studio_view
from test.storage.support import isolated_storage_test


def test_agent_studio_api_requires_manager_session():
    app = FastAPI()
    app.include_router(agent_studio_view.agent_studio_router)
    with patch.object(agent_studio_view, "_current_user", return_value=None):
        response = TestClient(app).post("/jxai/apijson/manager/agent-studio/agents/query", json={})
    assert response.status_code == 401
    assert response.json()["error"] == "未登录"


def test_agent_studio_api_lists_agents_for_authenticated_user():
    app = FastAPI()
    app.include_router(agent_studio_view.agent_studio_router)
    user = {"username": "alice", "is_admin": False}

    class FakeService:
        def list_agents(self, current_user):
            assert current_user is user
            return [{"id": 1, "name": "知识助手"}]

    with patch.object(agent_studio_view, "_current_user", return_value=user), patch.object(
        agent_studio_view, "_service", return_value=FakeService()
    ):
        response = TestClient(app).post("/jxai/apijson/manager/agent-studio/agents/query", json={})
    assert response.status_code == 200
    assert response.json()["agents"][0]["name"] == "知识助手"


def test_agent_studio_collection_api_returns_only_readable_collections():
    from models.manager.entities import CollectionOwner, User
    from test.storage.support import isolated_storage

    app = FastAPI()
    app.include_router(agent_studio_view.agent_studio_router)

    class FakeService:
        def list_collections(self):
            return ["books", "other-user", "jxai_kb_business"]

    with isolated_storage() as (database, _), patch.object(agent_studio_view, "_current_user", return_value={"username": "alice"}), patch.object(
        agent_studio_view, "_service", return_value=FakeService()
    ):
        with database.transaction() as session:
            session.add(User(username='alice', password_hash='unused', status='approved'))
            session.add(CollectionOwner(collection_name='books', owner_username='alice'))
        response = TestClient(app).post("/jxai/apijson/manager/agent-studio/collections", json={})
    assert response.status_code == 200
    assert response.json()["collections"] == ["books", "jxai_kb_business"]


@isolated_storage_test
def test_agent_studio_tools_api_returns_registered_tool_metadata():
    app = FastAPI()
    app.include_router(agent_studio_view.agent_studio_router)
    with patch.object(agent_studio_view, "_current_user", return_value={"username": "alice"}), patch.object(
        agent_studio_view, "get_default_runtime_engine", return_value="chat"
    ):
        response = TestClient(app).post("/jxai/apijson/manager/agent-studio/tools", json={})
    assert response.status_code == 200
    assert response.json()["default_engine"] == "chat"
    assert {item["id"] for item in response.json()["engines"]} == {"agent", "chat"}
    tools = response.json()["tools"]
    assert {item["id"] for item in tools} == {
        "knowledge_search", "read_only_sql", "format_sql", "inspect_json",
        "calculate", "current_datetime",
        "generate_document", "generate_spreadsheet", "transform_json", "process_text", "calculate_date",
        "search_my_files", "read_my_file", "ocr_my_files", "list_my_workflows", "inspect_my_workflow", "list_my_scheduled_tasks",
        "list_my_data_strategies", "search_my_templates",
    }
    assert all(item["name"] and item["description"] for item in tools)


def test_agent_studio_run_api_returns_generated_file_metadata():
    app = FastAPI()
    app.include_router(agent_studio_view.agent_studio_router)
    files = [{"filename": "report.md", "media_type": "text/markdown", "size_bytes": 10, "content_base64": "cmVwb3J0"}]

    class FakeService:
        def get_agent(self, agent_id):
            return {"id": agent_id, "agent_type": "dialogue"}

        def run(self, agent_id, question, user):
            assert agent_id == 1 and question == "生成报告" and user["username"] == "alice"
            return {"run_id": "run", "answer": "完成", "trace": [], "files": files}

    with patch.object(agent_studio_view, "_current_user", return_value={"username": "alice"}), patch.object(
        agent_studio_view, "_service", return_value=FakeService()
    ):
        response = TestClient(app).post("/jxai/apijson/manager/agent-studio/agents/1/run", json={"question": "生成报告"})
    assert response.status_code == 200
    assert response.json()["files"] == files


def test_agent_studio_run_api_forwards_optional_dialogue_history():
    app = FastAPI()
    app.include_router(agent_studio_view.agent_studio_router)
    history = [{"role": "user", "content": "之前的问题"}]

    class FakeService:
        def get_agent(self, agent_id):
            return {"id": agent_id, "agent_type": "dialogue"}

        def run(self, agent_id, question, user, history=None):
            assert (agent_id, question, user["username"]) == (4, "继续", "alice")
            assert history == [{"role": "user", "content": "之前的问题"}]
            return {"run_id": "run", "answer": "继续回答", "trace": []}

    with patch.object(agent_studio_view, "_current_user", return_value={"username": "alice"}), patch.object(
        agent_studio_view, "_service", return_value=FakeService()
    ):
        response = TestClient(app).post(
            "/jxai/apijson/manager/agent-studio/agents/4/run",
            json={"question": "继续", "history": history},
        )

    assert response.status_code == 200
    assert response.json()["answer"] == "继续回答"


def test_agent_studio_api_allows_other_users_to_trial_run():
    app = FastAPI()
    app.include_router(agent_studio_view.agent_studio_router)
    user = {"username": "bob", "is_admin": False}

    class FakeService:
        def get_agent(self, agent_id):
            return {"id": agent_id, "agent_type": "dialogue"}

        def run(self, agent_id, question, current_user):
            assert (agent_id, question, current_user) == (1, "测试", user)
            return {"run_id": "run-bob", "answer": "试运行成功", "trace": []}

    with patch.object(agent_studio_view, "_current_user", return_value=user), patch.object(
        agent_studio_view, "_service", return_value=FakeService()
    ):
        response = TestClient(app).post(
            "/jxai/apijson/manager/agent-studio/agents/1/run",
            json={"question": "测试"},
        )
    assert response.status_code == 200
    assert response.json()["answer"] == "试运行成功"


def test_agent_studio_publish_route_is_manager_authenticated_and_owner_scoped():
    app = FastAPI()
    app.include_router(agent_studio_view.agent_studio_router)
    user = {"username": "alice"}

    class FakeService:
        def publish_agent(self, agent_id, current_user):
            assert (agent_id, current_user) == (7, user)
            return {"id": 7, "api_enabled": 1}

    with patch.object(agent_studio_view, "_current_user", return_value=None):
        assert TestClient(app).post("/jxai/apijson/manager/agent-studio/agents/7/publish").status_code == 401
    with patch.object(agent_studio_view, "_current_user", return_value=user), patch.object(
        agent_studio_view, "_service", return_value=FakeService()
    ):
        response = TestClient(app).post("/jxai/apijson/manager/agent-studio/agents/7/publish")
    assert response.status_code == 200
    assert response.json()["agent"]["api_enabled"] == 1


def test_published_agent_api_requires_publication_and_does_not_expose_tool_trace():
    app = FastAPI()
    app.include_router(agent_studio_view.agent_studio_public_router)

    class FakeService:
        agent = {"id": 9, "api_enabled": 0}

        def get_agent(self, _agent_id):
            return self.agent

        def run_published(self, agent_id, question):
            assert (agent_id, question) == (9, "问题")
            return {
                "run_id": "abc123", "answer": "已发布回答", "duration_ms": 12,
                "trace": [{"input": "private tool input", "output": "private tool output"}],
            }

    service = FakeService()
    with patch.object(agent_studio_view, "_current_user", return_value=None), patch.object(
        agent_studio_view, "_service", return_value=service
    ):
        client = TestClient(app)
        unpublished = client.post("/jxai/apijson/agents/9/run", json={"question": "问题"})
        assert unpublished.status_code == 403
        service.agent["api_enabled"] = 1
        response = client.post("/jxai/apijson/agents/9/run", json={"question": "问题"})
    assert response.status_code == 200
    assert response.json()["answer"] == "已发布回答"
    assert "trace" not in response.json()


def test_workspace_document_contract_describes_browser_preview_payload():
    from utils.openapi_workspaces import CONTRACTS, AGENT_PREFIX

    read = CONTRACTS[('post', AGENT_PREFIX + '/agents/{agent_id}/workspace/files/read')]
    properties = read['responses']['200']['content']['application/json']['schema']['properties']['file']['properties']
    assert properties['is_binary']['type'] == 'boolean'
    assert properties['content_base64']['type'] == 'string'
    assert properties['preview_text']['type'] == 'string'
    assert properties['media_type']['type'] == 'string'
    preview = read['requestBody']['content']['application/json']['schema']['properties']['preview']
    assert preview['type'] == 'boolean'
    listing = CONTRACTS[('post', AGENT_PREFIX + '/agents/{agent_id}/workspace/files/query')]
    query_fields = listing['requestBody']['content']['application/json']['schema']['properties']
    assert query_fields['local_project_bound']['type'] == 'boolean'
    fields = listing['responses']['200']['content']['application/json']['schema']['properties']['files']['items']['properties']
    assert {'is_binary', 'media_type', 'content_sha256'}.issubset(fields)
    close = CONTRACTS[('post', AGENT_PREFIX + '/agents/{agent_id}/workspace/close')]
    reset = CONTRACTS[('post', AGENT_PREFIX + '/agents/{agent_id}/workspace/reset')]
    assert '服务器文件保留' in close['description']
    assert '创建时绑定的本地项目目录' in reset['description']


def test_agent_pin_route_is_authenticated_and_owner_scoped():
    app = FastAPI()
    app.include_router(agent_studio_view.agent_studio_router)

    class FakeService:
        def pin_agent(self, agent_id, pinned, user):
            assert agent_id == 7
            assert pinned is True
            assert user["username"] == "alice"
            return {"id": 7, "name": "知识助手", "is_pinned": True}

    with patch.object(agent_studio_view, "_current_user", return_value=None):
        assert TestClient(app).post(
            "/jxai/apijson/manager/agent-studio/agents/7/pin", json={"is_pinned": True}
        ).status_code == 401
    with patch.object(agent_studio_view, "_current_user", return_value={"username": "alice"}), patch.object(
        agent_studio_view, "_service", return_value=FakeService()
    ):
        response = TestClient(app).post(
            "/jxai/apijson/manager/agent-studio/agents/7/pin", json={"is_pinned": True}
        )
    assert response.status_code == 200
    assert response.json()["agent"]["is_pinned"] is True


def test_chat_agent_run_route_is_authenticated_and_forwards_history():
    app = FastAPI()
    app.include_router(agent_studio_view.agent_studio_router)

    class FakeService:
        def run_chat_agent(self, question, runtime_engine, history, user, tools, collections):
            assert question == "你好"
            assert runtime_engine == "agent"
            assert history == [{"role": "user", "content": "上一句"}]
            assert tools == ["calculate"]
            assert collections == ["handbook"]
            assert user["username"] == "alice"
            return {"answer": "你好", "trace": [], "runtime_engine": "agent", "duration_ms": 12, "run_id": "run"}

    payload = {"question": "你好", "runtime_engine": "agent", "history": [{"role": "user", "content": "上一句"}], "tools": ["calculate"], "collections": ["handbook"]}
    with patch.object(agent_studio_view, "_current_user", return_value=None):
        assert TestClient(app).post(
            "/jxai/apijson/manager/agent-studio/chat-agent/run", json=payload
        ).status_code == 401
    with patch.object(agent_studio_view, "_current_user", return_value={"username": "alice"}), patch.object(
        agent_studio_view, "_service", return_value=FakeService()
    ):
        response = TestClient(app).post("/jxai/apijson/manager/agent-studio/chat-agent/run", json=payload)
    assert response.status_code == 200
    assert response.json()["answer"] == "你好"
    assert response.json()["runtime_engine"] == "agent"

from test.storage.statements import record_statement
from test.storage.support import isolated_storage_test
from unittest.mock import patch
from functools import wraps
from tempfile import TemporaryDirectory

from agent.agent_studio import service as service_module
from agent.agent_studio.service import (
    AGENT_TOOLS,
    CHAT_AGENT_TOOL_IDS,
    AgentStudioPermissionError,
    AgentStudioService,
    normalize_agent_data,
)


def _isolated_workspace(test):
    @wraps(test)
    def run():
        with TemporaryDirectory() as directory, patch.object(service_module.config, "FILE_STORAGE_DIR", directory):
            return test()
    return run


def test_agent_tool_catalog_contains_the_supported_builtins():
    assert set(AGENT_TOOLS) == {
        "knowledge_search", "read_only_sql", "format_sql", "inspect_json",
        "calculate", "current_datetime",
        "generate_document", "generate_spreadsheet", "transform_json", "process_text", "calculate_date",
        "search_my_files", "read_my_file", "ocr_my_files", "list_my_workflows", "inspect_my_workflow", "list_my_scheduled_tasks",
        "list_my_data_strategies", "search_my_templates",
    }


@_isolated_workspace
@isolated_storage_test
def test_work_agent_project_directory_is_immutable_after_creation():
    service_module._tables_ready = False
    from test.storage.orm_support import MemoryDatabase

    database = MemoryDatabase()
    try:
        service = AgentStudioService(mysql_client=database)
        user = {"username": "alice"}
        agent = service.create_agent({
            "name": "项目助手", "instructions": "维护项目", "agent_type": "work",
            "project_name": "old-project",
        }, user)
        service.upload_workspace_files(agent["id"], user, [("README.md", b"keep me")])

        try:
            service.update_agent(agent["id"], {
                "name": agent["name"], "instructions": agent["instructions"],
                "agent_type": "work", "runtime_engine": agent["runtime_engine"],
                "project_name": "new-project",
            }, user)
            assert False, "an existing work agent cannot change its project directory"
        except ValueError as exc:
            assert "创建后不能更改" in str(exc)
        updated = service.update_agent(agent["id"], {
            "name": agent["name"], "instructions": agent["instructions"],
            "agent_type": "work", "runtime_engine": agent["runtime_engine"],
            "project_name": "old-project",
        }, user)
        assert updated["project_name"] == "old-project"
        assert service.get_workspace_file(agent["id"], "README.md", user)["content"] == "keep me"
    finally:
        database.storage.engine.dispose()


class FakeMySQLClient:
    last_error = None

    def __init__(self, agent_row=None):
        self.agent_row = agent_row or {
            "id": 12,
            "name": "数据助手",
            "description": "只读分析",
            "instructions": "谨慎回答",
            "model": "",
            "tools_json": '["read_only_sql"]',
            "collections_json": "[]",
            "api_enabled": 0,
            "api_name": "",
            "api_description": "",
            "created_by": "alice",
            "created_at": None,
            "updated_at": None,
        }
        self.calls = []

    def ensure_table_exists(self, *_schema):
        return True

    def execute_query(self, sql, params=None):
        sql, params = record_statement(sql, params)
        self.calls.append(("query", sql, params))
        if "FROM jxai_agent_studio WHERE id" in sql:
            return [self.agent_row]
        if "FROM jxai_agent_studio_run" in sql:
            return []
        return [self.agent_row]

    def execute_update(self, sql, params=None):
        sql, params = record_statement(sql, params)
        self.calls.append(("update", sql, params))
        return 1


@isolated_storage_test
def test_normalize_agent_data_rejects_unknown_tools_and_missing_knowledge_scope():
    base = {"name": "助手", "instructions": "遵循证据回答", "tools": ["shell"]}
    try:
        normalize_agent_data(base)
        assert False, "unknown tools must fail closed"
    except ValueError as exc:
        assert "未注册" in str(exc)

    base["tools"] = ["knowledge_search"]
    try:
        normalize_agent_data(base)
        assert False, "knowledge search must have an explicit scope"
    except ValueError as exc:
        assert "至少选择一个" in str(exc)


@isolated_storage_test
def test_normalize_agent_data_deduplicates_tools_and_collections():
    result = normalize_agent_data({
        "name": "  知识助手 ",
        "instructions": "谨慎引用证据",
        "tools": ["knowledge_search", "knowledge_search"],
        "collections": ["handbook", "handbook"],
    })
    assert result["name"] == "知识助手"
    assert result["tools"] == ["knowledge_search"]
    assert result["collections"] == ["handbook"]

    result = normalize_agent_data({
        "name": "工具助手",
        "instructions": "谨慎处理",
        "tools": ["format_sql", "inspect_json", "calculate", "current_datetime"],
    })
    assert result["tools"] == ["format_sql", "inspect_json", "calculate", "current_datetime"]


@isolated_storage_test
def test_normalize_work_agent_requires_project_and_does_not_enable_dialogue_tools():
    base = {"name": "代码助手", "instructions": "修改项目文件", "agent_type": "work"}
    try:
        normalize_agent_data(base)
        assert False, "work agents must have a selected project folder"
    except ValueError as exc:
        assert "项目文件夹" in str(exc)

    result = normalize_agent_data({
        **base,
        "project_name": "frontend",
        "tools": ["shell", "read_only_sql"],
        "collections": ["private"],
    })
    assert result["agent_type"] == "work"
    assert result["project_name"] == "frontend"
    assert result["tools"] == []
    assert result["collections"] == []


def test_agent_runtime_engine_is_independent_of_agent_type():
    dialogue_chat = normalize_agent_data({
        "name": "纯聊天助手", "instructions": "简洁回答", "agent_type": "dialogue",
        "runtime_engine": "chat",
    })
    work_chat = normalize_agent_data({
        "name": "项目咨询助手", "instructions": "回答项目问题", "agent_type": "work",
        "runtime_engine": "chat", "project_name": "frontend",
    })
    dialogue_agent = normalize_agent_data({
        "name": "工具助手", "instructions": "调用工具", "agent_type": "dialogue",
        "runtime_engine": "agent", "tools": ["calculate"],
    })

    assert dialogue_chat["runtime_engine"] == "chat"
    assert work_chat["runtime_engine"] == "chat"
    assert work_chat["project_name"] == "frontend"
    assert dialogue_agent["runtime_engine"] == "agent"


@_isolated_workspace
@isolated_storage_test
def test_agent_list_order_stays_by_creation_time_after_edit():
    from datetime import datetime
    from test.storage.orm_support import MemoryDatabase

    service_module._tables_ready = False
    database = MemoryDatabase()
    try:
        service = AgentStudioService(mysql_client=database)
        user = {"username": "alice"}
        older = service.create_agent({"name": "旧助手", "instructions": "回答问题"}, user)
        newer = service.create_agent({"name": "新助手", "instructions": "回答问题"}, user)
        table = service_module.StudioAgent_table
        database.execute_update(
            service_module.update(table).values(
                created_at=service_module.bindparam("p0"), updated_at=service_module.bindparam("p1"),
            ).where(table.c.id == service_module.bindparam("p2")),
            (datetime(2025, 1, 1), datetime(2025, 1, 1), older["id"]),
        )
        database.execute_update(
            service_module.update(table).values(
                created_at=service_module.bindparam("p0"), updated_at=service_module.bindparam("p1"),
            ).where(table.c.id == service_module.bindparam("p2")),
            (datetime(2025, 1, 2), datetime(2025, 1, 2), newer["id"]),
        )

        service.update_agent(older["id"], {"name": "旧助手已修改", "instructions": "回答问题"}, user)

        assert [agent["id"] for agent in service.list_agents(user)] == [newer["id"], older["id"]]
    finally:
        database.storage.engine.dispose()


def test_work_agents_require_project_folder_for_both_engines():
    for engine in ("agent", "chat"):
        try:
            normalize_agent_data({
                "name": "工作助手", "instructions": "直接改项目", "agent_type": "work",
                "runtime_engine": engine,
            })
            assert False, f"{engine} work agents need a project folder"
        except ValueError as exc:
            assert "项目文件夹" in str(exc)


@isolated_storage_test
def test_create_work_conversation_persists_application_generated_id():
    service_module._tables_ready = False
    from test.storage.orm_support import MemoryDatabase

    database = MemoryDatabase()
    try:
        service = AgentStudioService(mysql_client=database)
        agent = service.create_agent({
            "name": "项目助手",
            "instructions": "修改项目文件",
            "agent_type": "work",
            "project_name": "frontend",
        }, {"username": "alice"})
        conversation = service.create_work_conversation(agent["id"], {"username": "alice"})

        assert len(conversation["id"]) == 32
        assert conversation["title"] == "新对话"
        stored = service.list_work_conversations(agent["id"], {"username": "alice"})
        assert [item["id"] for item in stored] == [conversation["id"]]
    finally:
        database.storage.engine.dispose()


def test_agent_permissions_are_owner_or_admin_only():
    agent = {"created_by": "alice"}
    assert AgentStudioService.can_manage(agent, {"username": "alice"})
    assert AgentStudioService.can_manage(agent, {"username": "root", "is_admin": True})
    assert not AgentStudioService.can_manage(agent, {"username": "bob"})


def test_collection_options_use_sorted_live_chroma_collections_including_empty_ones():
    class FakeChroma:
        def list_collections_with_counts(self):
            return [
                {"name": "zeta", "document_count": 0},
                {"name": "books", "document_count": 12},
            ]

    service = AgentStudioService(mysql_client=FakeMySQLClient())
    with patch.object(service_module, "get_chroma_db", return_value=FakeChroma()):
        assert service.list_collections() == ["books", "zeta"]


@isolated_storage_test
def test_agent_run_persists_only_minimal_metadata_not_user_content():
    service_module._tables_ready = False
    mysql = FakeMySQLClient()
    service = AgentStudioService(mysql_client=mysql, runner=lambda _agent, _question: {
        "answer": "分析完成",
        "trace": [{"tool": "read_only_data_query", "status": "completed"}],
    })
    result = service.run(12, "不应被持久化的问题", {"username": "alice"})
    assert result["answer"] == "分析完成"
    inserts = [call for call in mysql.calls if call[0] == "update"]
    assert len(inserts) == 1
    sql, params = inserts[0][1], inserts[0][2]
    assert "jxai_agent_studio_run" in sql
    assert "不应被持久化的问题" not in sql
    assert "分析完成" not in sql
    assert params[3] == "completed"
    assert params[5] == 1


@isolated_storage_test
def test_other_users_can_trial_run_an_agent_without_edit_access():
    observed = {}
    service = AgentStudioService(
        mysql_client=FakeMySQLClient(),
        runner=lambda agent, question: observed.update(created_by=agent["created_by"]) or {"answer": f"{agent['name']}：{question}", "trace": []},
    )
    result = service.run(12, "试运行", {"username": "bob", "is_admin": False})
    assert result["answer"] == "数据助手：试运行"
    assert observed["created_by"] == "bob"


@isolated_storage_test
def test_default_agent_runner_uses_run_id_for_correlated_timing_logs():
    service_module._tables_ready = False
    service = AgentStudioService(mysql_client=FakeMySQLClient())
    with patch.object(service_module, "_run_agent", return_value={
        "answer": "完成", "trace": [],
    }) as runtime:
        result = service.run(12, "问题", {"username": "alice"})

    runtime.assert_called_once()
    assert runtime.call_args.kwargs["request_id"] == result["run_id"]


@isolated_storage_test
def test_agent_service_preserves_generated_files_in_run_response():
    service_module._tables_ready = False
    files = [{"file_id": "a" * 32, "filename": "report.md", "download_url": "/download", "size_bytes": 10}]
    service = AgentStudioService(mysql_client=FakeMySQLClient(), runner=lambda _agent, _question: {
        "answer": "完成", "trace": [], "files": files,
    })
    assert service.run(12, "生成报告", {"username": "alice"})["files"] == files


@isolated_storage_test
def test_agent_run_records_tool_count_when_runtime_fails_after_tool_activity():
    service_module._tables_ready = False
    mysql = FakeMySQLClient()

    class RuntimeFailure(RuntimeError):
        trace = [{"tool": "read_only_data_query", "status": "failed"}]

    def fail_after_tool(_agent, _question):
        raise RuntimeFailure("内部错误")

    service = AgentStudioService(mysql_client=mysql, runner=fail_after_tool)
    try:
        service.run(12, "问题", {"username": "alice"})
        assert False, "runtime errors should be surfaced as service errors"
    except service_module.AgentStudioError:
        pass

    insert = [call for call in mysql.calls if call[0] == "update"][0]
    assert insert[2][3] == "failed"
    assert insert[2][5] == 1


@isolated_storage_test
def test_non_owner_can_run_but_cannot_list_another_agents_runs():
    service_module._tables_ready = False
    service = AgentStudioService(mysql_client=FakeMySQLClient(), runner=lambda *_: {"answer": "x"})
    assert service.run(12, "问题", {"username": "bob"})["answer"] == "x"
    try:
        service.list_runs(12, {"username": "bob"})
        assert False, "non-owner run history must remain private"
    except AgentStudioPermissionError:
        pass


@_isolated_workspace
@isolated_storage_test
def test_delete_agent_also_removes_its_run_summaries():
    service_module._tables_ready = False
    mysql = FakeMySQLClient()
    service = AgentStudioService(mysql_client=mysql)
    assert service.delete_agent(12, {"username": "alice"})
    deletes = [call[1] for call in mysql.calls if call[0] == "update"]
    assert "DELETE FROM jxai_agent_studio_run WHERE agent_id = %s" in deletes[0]
    assert "DELETE FROM jxai_agent_studio WHERE id = %s" in deletes[1]


@isolated_storage_test
def test_publish_and_unpublish_agent_api_are_owner_scoped():
    service_module._tables_ready = False

    class MutableFakeMySQLClient(FakeMySQLClient):
        def execute_update(self, sql, params=None):
            sql, params = record_statement(sql, params)
            result = super().execute_update(sql, params)
            if "SET api_enabled = 1" in sql:
                self.agent_row.update(api_enabled=1, api_name=params[0], api_description=params[1])
            elif "SET api_enabled = 0" in sql:
                self.agent_row["api_enabled"] = 0
            return result

    mysql = MutableFakeMySQLClient()
    service = AgentStudioService(mysql_client=mysql)
    published = service.publish_agent(12, {"username": "alice"})
    assert published["api_enabled"] == 1
    assert published["api_name"] == "数据助手"
    assert service.unpublish_agent(12, {"username": "alice"})["api_enabled"] == 0
    try:
        service.publish_agent(12, {"username": "bob"})
        assert False, "non-owners must not publish an agent"
    except AgentStudioPermissionError:
        pass


@isolated_storage_test
def test_published_agent_run_uses_api_principal_and_requires_publication():
    service_module._tables_ready = False
    mysql = FakeMySQLClient()
    mysql.agent_row["api_enabled"] = 1
    def public_runner(agent, _question):
        assert agent["allow_project_tools"] is False
        return {"answer": "API 回答", "trace": [{"tool": "private", "output": "not public"}]}

    service = AgentStudioService(mysql_client=mysql, runner=public_runner)
    result = service.run_published(12, "问题")
    assert result["answer"] == "API 回答"
    run_insert = next(call for call in mysql.calls if call[0] == "update" and "INSERT INTO jxai_agent_studio_run" in call[1])
    assert run_insert[2][2] == "api"

    mysql.agent_row["api_enabled"] = 0
    try:
        service.run_published(12, "问题")
        assert False, "unpublished agents must not run through the public API"
    except AgentStudioPermissionError:
        pass


def test_fresh_agent_tables_include_publication_columns():
    from sqlalchemy import inspect
    from test.storage.orm_support import MemoryDatabase
    database = MemoryDatabase()
    try:
        AgentStudioService(mysql_client=database).init_tables()
        columns = {row['name'] for row in inspect(database.storage.engine).get_columns('jxai_agent_studio')}
        assert {'api_enabled', 'api_name', 'api_description', 'local_project_bound'}.issubset(columns)
    finally:
        database.storage.engine.dispose()


@_isolated_workspace
@isolated_storage_test
def test_work_message_persists_a_new_workspace_file():
    service_module._tables_ready = False
    from test.storage.orm_support import MemoryDatabase

    database = MemoryDatabase()
    try:
        service = AgentStudioService(mysql_client=database)
        user = {"username": "alice"}
        agent = service.create_agent({
            "name": "项目助手",
            "instructions": "只做最小必要的项目文件修改",
            "agent_type": "work",
            "project_name": "sample-project",
        }, user)
        uploaded = service.upload_workspace_files(
            agent["id"], user, [("existing.md", b"uploaded before conversation\n")],
        )
        assert uploaded["file_count"] == 1
        conversation = service.create_work_conversation(agent["id"], user)

        def write_new_file(_agent, _history, files, **_kwargs):
            files["README.md"] = {
                "base_content": None,
                "base_sha256": "",
                "content": b"created by test\n",
                "content_sha256": "",
            }
            files["src/app.py"] = {
                "base_content": None,
                "base_sha256": "",
                "content": b"print('demo')\n",
                "content_sha256": "",
            }
            return {"answer": "文件已创建", "trace": []}

        with patch.object(service_module, "run_work_agent", side_effect=write_new_file):
            result = service.send_work_message(
                agent["id"], conversation["id"], "新增 README.md", user,
            )

        saved = service.get_workspace_file(agent["id"], "README.md", user)
        assert saved["content"] == "created by test\n"
        assert saved["status"] == "new"
        assert service.get_workspace_file(agent["id"], "src/app.py", user)["content"] == "print('demo')\n"
        assert [item["path"] for item in result["files"]] == ["README.md", "existing.md", "src/app.py"]
        history = service.get_work_conversation(agent["id"], conversation["id"], user)
        assert [item["content"] for item in history["messages"]] == ["新增 README.md", "文件已创建"]
    finally:
        database.storage.engine.dispose()


@_isolated_workspace
@isolated_storage_test
def test_chat_work_message_reads_and_persists_workspace_file_changes():
    service_module._tables_ready = False
    from sqlalchemy import select
    from test.storage.orm_support import MemoryDatabase

    database = MemoryDatabase()
    try:
        service = AgentStudioService(mysql_client=database)
        user = {"username": "alice"}
        agent = service.create_agent({
            "name": "项目助手",
            "instructions": "可以调用工具",
            "agent_type": "work",
            "project_name": "sample-project",
        }, user)
        service.upload_workspace_files(agent["id"], user, [("README.md", b"must not enter model context")])
        agent = service.update_agent(agent["id"], {
            "name": agent["name"],
            "instructions": "只回答对话问题",
            "agent_type": "work",
            "runtime_engine": "chat",
            "project_name": agent["project_name"],
            "tools": [],
            "collections": [],
        }, user)
        conversation = service.create_work_conversation(agent["id"], user)
        progress = []

        def chat_only(_agent, _history, files, **_kwargs):
            assert files["README.md"]["content"] == b"must not enter model context"
            files["README.md"]["content"] = b"updated by plain chat\n"
            return {"answer": "已修改 README.md。", "trace": [{"tool": "write_file"}]}

        with patch.object(service_module, "run_work_agent", side_effect=chat_only):
            result = service.send_work_message(
                agent["id"], conversation["id"], "修改 README.md", user, on_progress=progress.append,
            )

        stored_files = database.execute_query(select(service_module.StudioWorkspaceFile_table.c.relative_path))
        assert result["message"]["content"] == "已修改 README.md。"
        assert result["message"]["metrics"]["elapsed_seconds"] >= 0
        assert result["message"]["metrics"]["queue_wait_seconds"] >= 0
        assert any(item["stage"] == "queue" and item["status"] == "completed" for item in progress)
        assert result["files"][0]["path"] == "README.md"
        assert result["files"][0]["status"] == "modified"
        assert stored_files == [], "new file bodies must stay on disk, not in MySQL"
        saved_message = service.get_work_conversation(agent["id"], conversation["id"], user)["messages"][-1]
        assert saved_message["metrics"]["elapsed_seconds"] >= 0
        assert saved_message["trace"] == [{"tool": "write_file"}]
        assert service.get_workspace_file(agent["id"], "README.md", user)["content"] == "updated by plain chat\n"
    finally:
        database.storage.engine.dispose()


@_isolated_workspace
@isolated_storage_test
def test_chat_generated_documents_survive_persistence_download_and_keep():
    import base64
    import hashlib
    from test.storage.orm_support import MemoryDatabase

    service_module._tables_ready = False
    database = MemoryDatabase()
    try:
        service = AgentStudioService(mysql_client=database)
        user = {'username': 'alice'}
        agent = service.create_agent({
            'name': '文档助手', 'instructions': '直接生成文档', 'agent_type': 'work',
            'runtime_engine': 'chat', 'project_name': 'reports',
        }, user)
        conversation = service.create_work_conversation(agent['id'], user)

        class ChatClient:
            def chat(self, messages, **kwargs):
                import json
                changes = [{'path': '报告.' + fmt, 'content': '# 中文报告\n测试正文'} for fmt in ('docx', 'md', 'pdf')]
                changes += [{'path': '数据.' + fmt, 'rows': [['名称', '金额'], ['测试', 123]]} for fmt in ('xlsx', 'csv')]
                return {'success': True, 'data': {'choices': [{'message': {'content': json.dumps({
                    'answer': '五份文件已生成。', 'changes': changes,
                }, ensure_ascii=False)}}]}}

        with patch('agent.agent_studio.work_runtime.get_llm_client', return_value=ChatClient()):
            result = service.send_work_message(agent['id'], conversation['id'], '生成五份文件', user)
        assert len(result['files']) == 5
        assert sum(item['is_binary'] for item in result['files']) == 3
        for item in result['files']:
            saved = service.get_workspace_file(agent['id'], item['path'], user)
            payload = base64.b64decode(saved['content_base64']) if saved['is_binary'] else saved['content'].encode('utf-8')
            assert hashlib.sha256(payload).hexdigest() == saved['content_sha256']
            assert saved['media_type'] != 'text/plain'
            service.keep_workspace_file(agent['id'], item['path'], saved['content_sha256'], user)
            assert service.get_workspace_file(agent['id'], item['path'], user)['status'] == 'kept'
    finally:
        database.storage.engine.dispose()


@_isolated_workspace
@isolated_storage_test
def test_agent_pin_is_owner_scoped_and_orders_pinned_agents_first():
    from test.storage.orm_support import MemoryDatabase

    service_module._tables_ready = False
    database = MemoryDatabase()
    try:
        service = AgentStudioService(mysql_client=database)
        alice = {'username': 'alice'}
        bob = {'username': 'bob'}
        older = service.create_agent({'name': '先创建', 'instructions': 'a'}, alice)
        newer = service.create_agent({'name': '后创建', 'instructions': 'b'}, alice)
        assert [agent['id'] for agent in service.list_agents(alice)] == [newer['id'], older['id']]
        assert service.list_agents(alice)[0]['is_pinned'] is False

        pinned = service.pin_agent(older['id'], True, alice)
        assert pinned['is_pinned'] is True
        assert [agent['id'] for agent in service.list_agents(alice)][0] == older['id']

        try:
            service.pin_agent(older['id'], False, bob)
            raise AssertionError('non-owner pin must be rejected')
        except AgentStudioPermissionError:
            pass
        admin = {'username': 'admin', 'is_admin': True}
        assert service.pin_agent(older['id'], False, admin)['is_pinned'] is False
    finally:
        database.storage.engine.dispose()


def test_chat_agent_defaults_to_pure_chat_and_enables_tools_on_switch():
    service = AgentStudioService()
    calls = []

    def fake_run(profile, question, request_id=None, on_event=None, history=None):
        calls.append({"profile": profile, "question": question, "history": history})
        return {"answer": f"answer:{question}", "trace": []}

    service.list_collections = lambda: ["handbook"]
    with patch.object(service_module, "_run_agent", side_effect=fake_run):
        chat = service.run_chat_agent("你好", "chat", [{"role": "user", "content": "上一句"}], {"username": "alice"})
        assert chat["runtime_engine"] == "chat"
        assert calls[0]["profile"]["tools"] == []
        assert calls[0]["profile"]["runtime_engine"] == "chat"
        assert calls[0]["history"] == [{"role": "user", "content": "上一句"}]

        agent = service.run_chat_agent("查一下", "agent", [], {"username": "alice"})
        assert agent["runtime_engine"] == "agent"
        assert calls[1]["profile"]["tools"] == list(CHAT_AGENT_TOOL_IDS)
        assert "generate_document" not in CHAT_AGENT_TOOL_IDS
        assert calls[1]["profile"]["runtime_engine"] == "agent"
        assert calls[1]["history"] == []

        service.run_chat_agent(
            "只看这些", "agent", [], {"username": "alice"},
            tools=["calculate", "generate_document", "unknown_tool"],
            collections=["handbook", " ", ""],
        )
        assert calls[2]["profile"]["tools"] == ["calculate"]
        assert calls[2]["profile"]["collections"] == ["handbook"]

        service.run_chat_agent(
            "现在几点", "chat", [], {"username": "alice"},
            tools=["current_datetime", "unknown_tool"], collections=[],
        )
        assert calls[3]["profile"]["runtime_engine"] == "chat"
        assert calls[3]["profile"]["tools"] == ["current_datetime"]


def test_personal_dialogue_agent_run_forwards_bounded_history_to_runtime():
    service = AgentStudioService()
    calls = []
    agent = {
        "id": 23, "name": "帮助助手", "agent_type": "dialogue", "runtime_engine": "chat",
        "model": "test-model", "instructions": "回答帮助问题", "tools": ["calculate"],
        "collections": [],
    }

    def fake_run(profile, question, request_id=None, on_event=None, history=None):
        calls.append({"profile": profile, "question": question, "history": history})
        return {"answer": "继续回答", "trace": []}

    service.get_agent = lambda agent_id: agent if agent_id == 23 else None
    service._record_run = lambda *args: None
    with patch.object(service_module, "_run_agent", side_effect=fake_run):
        result = service.run(
            23, "继续", {"username": "alice"},
            history=[{"role": "user", "content": "之前的问题"}, {"role": "assistant", "content": "之前的回答"}],
        )

    assert result["answer"] == "继续回答"
    assert calls[0]["profile"]["id"] == 23
    assert calls[0]["profile"]["created_by"] == "alice"
    assert calls[0]["question"] == "继续"
    assert calls[0]["history"] == [
        {"role": "user", "content": "之前的问题"},
        {"role": "assistant", "content": "之前的回答"},
    ]

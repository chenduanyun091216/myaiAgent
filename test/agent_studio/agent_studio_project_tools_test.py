from unittest.mock import patch

from agent.agent_studio.runtime import build_agent_tools


def _tools(*names, **profile):
    return {
        item.name: item
        for item in build_agent_tools({"created_by": "alice", "tools": list(names), **profile})
    }


def test_project_tools_are_explicitly_selected_and_disabled_for_published_runs():
    assert not _tools()
    assert "search_my_files" in _tools("search_my_files")
    assert not _tools("search_my_files", allow_project_tools=False)
    assert set(_tools(
        "search_my_files", "read_my_file", "ocr_my_files", "list_my_workflows", "inspect_my_workflow",
        "list_my_scheduled_tasks", "list_my_data_strategies", "search_my_templates",
    )) == {
        "search_my_files", "read_my_file", "ocr_my_files", "list_my_workflows", "inspect_my_workflow",
        "list_my_scheduled_tasks", "list_my_data_strategies", "search_my_templates",
    }


def test_file_tools_scope_listing_and_reading_to_visible_non_chat_files():
    class FakeStorage:
        def list_files(self, **kwargs):
            assert kwargs["username"] == "alice" and kwargs["is_admin"] is False
            if kwargs["query"] == "file-1":
                return {"files": [{"file_id": "file-1", "filename": "guide.txt", "source": "upload", "size_bytes": 4}]}
            return {"total": 1, "files": [{"file_id": "file-1", "filename": "guide.txt", "source": "upload", "size_bytes": 4}]}

        def read_bytes(self, _file_id):
            return b"body"

    tools = _tools("search_my_files", "read_my_file")
    with patch("models.files.storage.FileStorageService", return_value=FakeStorage()), patch(
        "models.document_import.service.extract_chat_text", return_value="document body"
    ) as extract:
        assert '"file_id": "file-1"' in tools["search_my_files"].invoke({"query": "guide"})
        assert tools["read_my_file"].invoke({"file_id": "file-1"}) == "document body"
        extract.assert_called_once_with("guide.txt", b"body")


def test_file_tool_refuses_invisible_and_microchat_files():
    class FakeStorage:
        def list_files(self, **_kwargs):
            return {"files": [{"file_id": "file-1", "filename": "chat.txt", "source": "microchat", "size_bytes": 4}]}

    tool = _tools("read_my_file")["read_my_file"]
    with patch("models.files.storage.FileStorageService", return_value=FakeStorage()):
        try:
            tool.invoke({"file_id": "file-1"})
        except ValueError as exc:
            assert "无权读取" in str(exc)
        else:
            raise AssertionError("chat attachments must not be exposed")


def test_ocr_tool_recognizes_multiple_visible_images_and_mixed_documents():
    names = {"pdf-1": "scan.pdf", "image-1": "photo.png", "word-1": "mixed.docx"}

    class FakeStorage:
        def list_files(self, **kwargs):
            filename = names[kwargs["query"]]
            return {"files": [{"file_id": kwargs["query"], "filename": filename, "source": "upload", "size_bytes": 4}]}

        def read_bytes(self, file_id):
            return file_id.encode()

    tool = _tools("ocr_my_files")["ocr_my_files"]
    with patch("models.files.storage.FileStorageService", return_value=FakeStorage()), patch(
        "models.document_import.service.extract_chat_text",
        side_effect=lambda filename, _data: {
            ".pdf": "扫描件文字", ".png": "图片文字", ".docx": "Word 正文和图片文字",
        }[filename[filename.rfind("."):]],
    ):
        result = tool.invoke({"file_ids": ["pdf-1", "image-1", "word-1"]})
    assert "扫描件文字" in result and "图片文字" in result and "Word 正文和图片文字" in result
    assert result.index("scan.pdf") < result.index("photo.png")


def test_ocr_tool_refuses_more_than_five_files():
    tool = _tools("ocr_my_files")["ocr_my_files"]
    try:
        tool.invoke({"file_ids": ["a", "b", "c", "d", "e", "f"]})
    except ValueError as exc:
        assert "1 至 5" in str(exc)
    else:
        raise AssertionError("OCR tool must cap batch size")


def test_workflow_tools_scope_to_owner_and_omit_configuration():
    class FakeWorkflowService:
        def list_workflows(self, username, is_admin):
            assert username == "alice" and is_admin is False
            return [{"id": 3, "name": "我的流程", "created_by": "alice", "definition_json": "secret"}]

        def get_workflow(self, _workflow_id):
            return {
                "id": 3, "name": "我的流程", "created_by": "alice",
                "definition": {
                    "nodes": [
                        {"id": "start", "type": "start", "config": {"url": "secret", "input_params": [{"name": "q", "type": "string", "required": True}]}},
                        {"id": "end", "type": "end", "config": {"secret": "hidden"}},
                    ],
                    "edges": [{"source": "start", "target": "end"}],
                },
            }

    tools = _tools("list_my_workflows", "inspect_my_workflow")
    with patch("models.workflow.service.WorkflowService", FakeWorkflowService):
        listed = tools["list_my_workflows"].invoke({})
        inspected = tools["inspect_my_workflow"].invoke({"workflow_id": 3})
    assert "secret" not in listed
    assert "secret" not in inspected
    assert '"source": "start"' in inspected


def test_workflow_inspection_rejects_other_owners():
    class FakeWorkflowService:
        def get_workflow(self, _workflow_id):
            return {"id": 3, "created_by": "bob", "definition": {}}

    tool = _tools("inspect_my_workflow")["inspect_my_workflow"]
    with patch("models.workflow.service.WorkflowService", FakeWorkflowService):
        try:
            tool.invoke({"workflow_id": 3})
        except ValueError as exc:
            assert "无权查看" in str(exc)
        else:
            raise AssertionError("other users' workflows must not be exposed")


def test_scheduler_tool_only_returns_owner_task_schedule_and_status():
    class FakeSchedulerService:
        def list_tasks(self, owner_username):
            assert owner_username == "alice"
            return [{
                "id": 7, "task_name": "每日汇总", "task_type": "sql", "schedule_type": "daily",
                "schedule_text": "每天 09:00", "enabled": True, "last_run_status": "success",
                "config": {"password": "secret"}, "created_by": "alice",
            }]

    tool = _tools("list_my_scheduled_tasks")["list_my_scheduled_tasks"]
    with patch("models.scheduler.service.SchedulerService", FakeSchedulerService):
        result = tool.invoke({})
    assert "每日汇总" in result and "success" in result
    assert "secret" not in result and "config" not in result


def test_data_strategy_tool_omits_connection_and_sql_configuration():
    class FakeStrategyService:
        def list_strategies(self, owner_username):
            assert owner_username == "alice"
            return [{
                "id": 9, "strategy_name": "夜间同步", "enabled": True, "schedule_type": "daily",
                "last_run_status": "success", "source_where": "private", "delete_where": "private",
            }]

    tool = _tools("list_my_data_strategies")["list_my_data_strategies"]
    with patch("models.data_distribution.service.DataDistributionService", FakeStrategyService), patch(
        "models.data_integration.service.DataIntegrationService", FakeStrategyService
    ):
        result = tool.invoke({})
    assert "夜间同步" in result and "success" in result
    assert "private" not in result


def test_template_search_only_returns_the_current_owner_templates():
    class FakeTemplateService:
        def list_templates(self):
            return [
                {"identifier": "alice-prompt", "prompt": "my template", "created_by": "alice"},
                {"identifier": "bob-prompt", "prompt": "other template", "created_by": "bob"},
            ]

    tool = _tools("search_my_templates")["search_my_templates"]
    with patch("models.llm.templates.PromptTemplateService", FakeTemplateService):
        result = tool.invoke({"query": "template"})
    assert "alice-prompt" in result and "bob-prompt" not in result

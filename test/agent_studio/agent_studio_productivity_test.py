import io
import json
import base64
from unittest.mock import patch

from docx import Document
from openpyxl import load_workbook

from agent.agent_studio.runtime import build_agent_tools, run_agent


def _tools(files=None):
    return {item.name: item for item in build_agent_tools({
        "created_by": "alice", "name": "报告助手", "tools": [
            "generate_document", "generate_spreadsheet", "transform_json", "process_text", "calculate_date",
        ],
    }, files)}


def test_generated_files_are_returned_in_memory_without_storage():
    files = []
    tools = _tools(files)
    with patch("models.files.storage.FileStorageService") as storage:
        for fmt in ("docx", "md"):
            result = json.loads(tools["generate_document"].invoke({"content": "# 示例报告\n正文\n- 项目", "filename": "../报告", "format": fmt}))
            assert "content_base64" not in result
        for fmt in ("xlsx", "csv"):
            result = json.loads(tools["generate_spreadsheet"].invoke({"rows_json": '[{"名称":"=1+1","金额":12.5}]', "format": fmt}))
            assert "content_base64" not in result
    storage.assert_not_called()
    assert len(files) == 4
    for item in files:
        raw = base64.b64decode(item["content_base64"])
        assert "/" not in item["filename"] and "\\" not in item["filename"]
        if item["filename"].endswith(".docx"):
            doc = Document(io.BytesIO(raw))
            assert [p.text for p in doc.paragraphs] == ["示例报告", "正文", "项目"]
            assert doc.paragraphs[0].style.name == "Heading 1"
        elif item["filename"].endswith(".md"):
            assert raw.decode("utf-8").startswith("# 示例报告")
        elif item["filename"].endswith(".xlsx"):
            workbook = load_workbook(io.BytesIO(raw))
            assert workbook.active["A2"].value == "=1+1"
            assert workbook.active["A2"].data_type == "s"
            assert workbook.active["B2"].value == 12.5
            workbook.close()
        else:
            assert "'=1+1,12.5" in raw.decode("utf-8-sig")
    try:
        tools["generate_document"].invoke({"content": "第五份"})
    except ValueError as exc:
        assert "4 个文件" in str(exc)
    else:
        raise AssertionError("file quota was not enforced")


def test_tool_authorization_and_bad_input_do_not_write_files():
    assert not build_agent_tools({"tools": []})
    tools = _tools()
    with patch("models.files.storage.FileStorageService") as storage:
        for name, args in (
            ("generate_document", {"content": "", "format": "docx"}),
            ("generate_document", {"content": "a", "format": "exe"}),
            ("generate_spreadsheet", {"rows_json": "{}"}),
            ("generate_spreadsheet", {"rows_json": "[[1]]", "format": "exe"}),
        ):
            try:
                tools[name].invoke(args)
            except ValueError:
                pass
            else:
                raise AssertionError(f"invalid input accepted by {name}")
        storage.assert_not_called()


def test_json_transform_preserves_values_and_extracts_fields():
    tool = _tools()["transform_json"]
    assert json.loads(tool.invoke({"payload": '{"items":[{"n":12}]}', "action": "extract", "path": "items.0.n"})) == 12
    assert json.loads(tool.invoke({"payload": '[{"a":12},{"b":true}]', "action": "to_rows"})) == [["a", "b"], [12, ""], ["", True]]
    assert json.loads(tool.invoke({"payload": '{"code":"__import__(1)"}'}))["code"] == "__import__(1)"


def test_text_processing_and_output_limit():
    tool = _tools()["process_text"]
    assert tool.invoke({"text": "a\nb\na", "action": "dedupe"}) == "a\nb"
    assert tool.invoke({"text": "a.b a.b", "action": "replace", "search": "a.b", "replacement": "c"}) == "c c"
    assert json.loads(tool.invoke({"text": "one two\nthree"}))["words"] == 3
    try:
        tool.invoke({"text": "a" * 1000, "action": "replace", "search": "a", "replacement": "b" * 1000})
    except ValueError:
        pass
    else:
        raise AssertionError("unbounded replacement accepted")


def test_date_calculation_supports_leap_days_and_timezones():
    tool = _tools()["calculate_date"]
    assert tool.invoke({"date": "2024-02-28", "days": 1}) == "2024-02-29"
    assert tool.invoke({"date": "2026-01-01", "days": -1}) == "2025-12-31"
    assert json.loads(tool.invoke({"date": "2026-10-03T00:00:00+08:00", "action": "diff", "other_date": "2026-10-03T00:00:00+00:00"}))["seconds"] == 28800


def test_runtime_returns_files_even_when_model_answer_omits_links():
    from langchain_core.messages import AIMessage

    class FakeGraph:
        def __init__(self, tools):
            self.tools = tools

        async def ainvoke(self, _input, config):
            self.tools[0].invoke({"content": "生成内容", "format": "md"})
            return {"messages": [AIMessage(content="完成")]}

    with patch("models.files.storage.FileStorageService") as storage, patch(
        "agent.agent_studio.runtime.create_chat_model", return_value=object()
    ), patch("agent.agent_studio.runtime.create_agent", side_effect=lambda **kw: FakeGraph(kw["tools"])):
        result = run_agent({"created_by": "alice", "tools": ["generate_document"]}, "生成文件")
    assert result["answer"] == "完成"
    assert len(result["files"]) == 1
    assert base64.b64decode(result["files"][0]["content_base64"]) == "生成内容".encode()
    storage.assert_not_called()


def test_parallel_generation_enforces_the_shared_file_quota():
    from concurrent.futures import ThreadPoolExecutor

    files = []
    tool = _tools(files)["generate_document"]

    def generate(index):
        try:
            tool.invoke({"content": str(index), "format": "md"})
            return True
        except ValueError:
            return False

    with patch("models.files.storage.FileStorageService") as storage, ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(generate, range(8))) == 4
    assert len(files) == 4
    storage.assert_not_called()

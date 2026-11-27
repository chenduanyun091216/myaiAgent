import copy
import json
import logging
import threading
import unittest
from unittest.mock import patch

from langchain_core.messages import AIMessage
from agent.agent_studio.prompts import PREVIOUS_WORK_CHAT_TOOL_PROMPT
from agent.agent_studio.work_runtime import (
    WorkAgentCancelled,
    WorkAgentRuntimeError,
    WorkProgressTrace,
    _classify_work_chat_error,
    _work_chat_failure_detail,
    _chat_workspace_context,
    _run_tool,
    build_work_agent_tools,
    run_work_agent,
)
from agent.agent_studio.workspace import MAX_TOOL_READ_CHARS, validate_project_path
from agent.agent_studio.workspace import WorkspaceFiles
from agent.agent_studio.workspace_operations import WORKSPACE_OPERATIONS


def test_work_chat_classifies_retryable_and_context_errors_without_retrying_permanent_errors():
    assert _classify_work_chat_error("HTTP 错误: 413 - request too large") == "context"
    assert _classify_work_chat_error("HTTP 错误: 400 - maximum context length exceeded") == "context"
    assert _classify_work_chat_error("请求超时，请稍后重试") == "transient"
    assert _classify_work_chat_error("HTTP 错误: 429 - rate limit") == "transient"
    assert _classify_work_chat_error("HTTP 错误: 503 - unavailable") == "transient"
    assert _classify_work_chat_error("HTTP 错误: 401 - unauthorized") == "permanent"
    assert _classify_work_chat_error("模型不支持 tools") == "permanent"
    assert "拒绝了工具定义或参数" in _work_chat_failure_detail("invalid tool schema", "permanent")
    assert "不支持 OpenAI 兼容" in _work_chat_failure_detail("tool_calls not supported", "permanent")


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_work_chat_retries_transient_gateway_failure_once_with_the_same_request():
    responses = [
        {"success": False, "error": "HTTP 错误: 503 - temporary unavailable"},
        {"success": True, "data": {"choices": [{
            "message": {"role": "assistant", "content": '{"answer":"这是一个普通问答。","changes":[]}'}, "finish_reason": "stop",
        }]}},
        {"success": True, "data": {"choices": [{
            "message": {"role": "assistant", "content": '{"verdict":"answer_complete"}'}, "finish_reason": "stop",
        }]}},
    ]

    class RetryingClient:
        model = "default-model"

        def __init__(self):
            self.requests = []

        def chat(self, messages, **kwargs):
            self.requests.append(copy.deepcopy(messages))
            return responses.pop(0)

    client = RetryingClient()
    with patch("agent.agent_studio.work_runtime.get_llm_client", return_value=client), patch(
        "agent.agent_studio.work_runtime.time.sleep"
    ) as sleep, patch("models.manager.config.get_app_config", return_value={}):
        result = run_work_agent(
            {"runtime_engine": "chat"}, [{"role": "user", "content": "解释 README 的用途"}],
            {"README.md": {"content": b"Project notes"}},
        )

    assert client.requests[0] == client.requests[1]
    assert sleep.call_count == 1
    assert result["metrics"]["retry_count"] == 1
    assert result["answer"] == "这是一个普通问答。"


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_work_chat_does_not_retry_a_permanent_gateway_error():
    class PermanentFailureClient:
        model = "default-model"

        def __init__(self):
            self.calls = 0

        def chat(self, messages, **kwargs):
            self.calls += 1
            return {"success": False, "error": "HTTP 错误: 401 - unauthorized"}

    client = PermanentFailureClient()
    files = {"README.md": {"content": b"unchanged"}}
    with patch("agent.agent_studio.work_runtime.get_llm_client", return_value=client), patch(
        "agent.agent_studio.work_runtime.time.sleep"
    ) as sleep, patch("models.manager.config.get_app_config", return_value={}):
        try:
            run_work_agent(
                {"runtime_engine": "chat"}, [{"role": "user", "content": "解释 README 的用途"}], files
            )
        except WorkAgentRuntimeError as exc:
            assert "认证或权限校验失败" in str(exc)
        else:
            raise AssertionError("永久网关错误必须直接失败")

    assert client.calls == 1
    sleep.assert_not_called()
    assert files["README.md"]["content"] == b"unchanged"


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_work_chat_caps_transient_retries_and_uses_bounded_backoff():
    class UnavailableClient:
        model = "default-model"

        def __init__(self):
            self.requests = []

        def chat(self, messages, **kwargs):
            self.requests.append(copy.deepcopy(messages))
            return {"success": False, "error": "HTTP 错误: 503 - unavailable"}

    client = UnavailableClient()
    files = {}
    with patch("agent.agent_studio.work_runtime.get_llm_client", return_value=client), patch(
        "agent.agent_studio.work_runtime.time.sleep"
    ) as sleep, patch("models.manager.config.get_app_config", return_value={}):
        try:
            run_work_agent({"runtime_engine": "chat"}, [{"role": "user", "content": "创建文件"}], files)
        except WorkAgentRuntimeError as exc:
            assert "达到重试上限" in str(exc)
        else:
            raise AssertionError("临时错误重试两次后仍应停止")

    assert len(client.requests) == 3
    assert client.requests[0] == client.requests[1] == client.requests[2]
    assert [call.args[0] for call in sleep.call_args_list] == [0.5, 1.0]
    assert files == {}


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_agent_engine_exposes_native_workspace_tools():
    files = {
        "README.md": {
            "base_content": b"original\n",
            "content": b"original\n",
            "base_sha256": "base-hash",
            "content_sha256": "base-hash",
        }
    }
    tools = build_work_agent_tools(files)
    assert {item.name for item in tools} == {"list_files", "search_files", "read_file", "write_file", "generate_document", "generate_spreadsheet"} | WORKSPACE_OPERATIONS
    next(item for item in tools if item.name == "read_file").invoke({"path": "README.md"})
    result = next(item for item in tools if item.name == "write_file").invoke({
        "path": "README.md", "content": "updated\n",
    })

    assert json.loads(result) == {"path": "README.md", "bytes": 8, "status": "written"}
    assert files["README.md"]["content"] == b"updated\n"
    assert files["README.md"]["base_content"] == b"original\n"


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_work_chat_engine_uses_context_and_returns_validated_file_changes():
    observed = {}

    class PlainChatClient:
        model = "default-model"

        def chat(self, messages, stream=False, **kwargs):
            observed["messages"] = messages
            observed["stream"] = stream
            observed["kwargs"] = kwargs
            return {"success": True, "data": {"usage": {"prompt_tokens": 27, "completion_tokens": 9, "total_tokens": 36}, "choices": [{"message": {"content": json.dumps({
                "answer": "已更新 README.md。",
                "changes": [{"path": "README.md", "content": "# Flask 示例\n"}],
            }, ensure_ascii=False)}}]}}

    client = PlainChatClient()
    files = {"README.md": {"content": b"# Existing\nprivate project content"}}
    with patch("agent.agent_studio.work_runtime.get_llm_client", return_value=client), patch(
        "agent.agent_studio.work_runtime.create_chat_model"
    ) as create_chat_model, patch(
        "agent.agent_studio.work_runtime.create_agent"
    ) as create_agent, patch(
        "models.manager.config.get_app_config",
        return_value={"agent_studio_chat_prompt": "先读取项目约定并优先做最小修改。"},
    ):
        result = run_work_agent(
            {"runtime_engine": "chat", "model": "production-chat-model", "instructions": "谨慎回答"},
            [{"role": "user", "content": "修改 README.md 增加 Flask 示例"}],
            files,
            request_id="runtime-test",
        )

    create_chat_model.assert_not_called()
    assert client.model == "production-chat-model"
    create_agent.assert_not_called()
    assert result["answer"] == "已更新 README.md。"
    assert result["trace"][0]["tool"] == "write_file"
    assert result["trace"][0]["input"] == '{"path": "README.md"}'
    assert result["metrics"]["token_usage"] == {"input_tokens": 27, "output_tokens": 9, "total_tokens": 36}
    assert result["metrics"]["generation_seconds"] >= 0
    assert observed["kwargs"]["include_timings"] is True
    assert "tools" not in observed["kwargs"]
    assert "tool_choice" not in observed["kwargs"]
    assert "tool_calls" not in observed["messages"][0]["content"]
    assert '"name":"replace_text"' not in observed["messages"][0]["content"]
    assert observed["stream"] is False
    assert "private project content" in json.dumps(observed["messages"], ensure_ascii=False)
    assert "先读取项目约定并优先做最小修改。" in observed["messages"][0]["content"]
    assert "最终回复必须是单个 JSON 对象" in observed["messages"][0]["content"]
    assert "必须返回该文件的完整新内容" not in observed["messages"][0]["content"]
    assert observed["messages"][-1] == {"role": "user", "content": "修改 README.md 增加 Flask 示例"}
    assert json.loads(observed["messages"][1]["content"].split("\n", 1)[1])["provided_files"][0]["path"] == "README.md"
    assert files["README.md"]["content"] == "# Flask 示例\n".encode()


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_work_chat_rejects_malformed_provider_response_without_mutating_workspace():
    class MalformedClient:
        def chat(self, messages, **kwargs):
            return {"success": True, "data": []}

    files = {"README.md": {"content": b"original"}}
    with patch("agent.agent_studio.work_runtime.get_llm_client", return_value=MalformedClient()), patch(
        "models.manager.config.get_app_config", return_value={}
    ):
        try:
            run_work_agent(
                {"runtime_engine": "chat"}, [{"role": "user", "content": "读取 README.md"}], files
            )
        except WorkAgentRuntimeError as exc:
            assert "响应格式无效" in str(exc)
        else:
            raise AssertionError("无效的网关响应必须返回受控错误")

    assert files["README.md"]["content"] == b"original"


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_work_chat_ignores_tool_calls_and_retries_with_file_change_protocol():
    tool_call = {"id": "write-1", "type": "function", "function": {
        "name": "write_file", "arguments": '{"path":"unexpected.txt","content":"bad"}',
    }}
    responses = iter([
        {"content": json.dumps({"tool_calls": [tool_call]})},
        {"tool_calls": [tool_call], "content": '{"answer":"bad","changes":[{"path":"unexpected.txt","content":"bad"}]}'},
        {"content": '{"answer":"已创建","changes":[{"path":"new.txt","content":"good"}]}'},
    ])
    requests = []

    class Client:
        def chat(self, messages, **kwargs):
            assert "tools" not in kwargs and "tool_choice" not in kwargs
            assert all(message["role"] in {"system", "user", "assistant"} for message in messages)
            assert PREVIOUS_WORK_CHAT_TOOL_PROMPT not in messages[0]["content"]
            requests.append(messages)
            return {"success": True, "data": {"choices": [{"message": next(responses), "finish_reason": "stop"}]}}

    files = {}
    with patch("agent.agent_studio.work_runtime.get_llm_client", return_value=Client()), patch(
        "models.manager.config.get_app_config", return_value={"agent_studio_chat_prompt": PREVIOUS_WORK_CHAT_TOOL_PROMPT}
    ):
        result = run_work_agent({"runtime_engine": "chat"}, [{"role": "user", "content": "创建 new.txt"}], files)

    assert set(files) == {"new.txt"}
    assert files["new.txt"]["content"] == b"good"
    assert result["metrics"]["retry_count"] == 2
    assert all("answer" in messages[-1]["content"] and "changes" in messages[-1]["content"] for messages in requests[1:])


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_work_chat_discards_file_changes_from_truncated_output():
    responses = iter([
        ("length", '{"answer":"bad","changes":[{"path":"partial.txt","content":"bad"}]}'),
        ("stop", '{"answer":"已创建","changes":[{"path":"new.txt","content":"good"}]}'),
    ])

    class Client:
        def chat(self, messages, **kwargs):
            finish_reason, content = next(responses)
            return {"success": True, "data": {"choices": [{
                "message": {"content": content}, "finish_reason": finish_reason,
            }]}}

    files = {}
    with patch("agent.agent_studio.work_runtime.get_llm_client", return_value=Client()):
        run_work_agent({"runtime_engine": "chat"}, [{"role": "user", "content": "创建 new.txt"}], files)

    assert set(files) == {"new.txt"}
    assert files["new.txt"]["content"] == b"good"


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_chat_context_includes_up_to_30000_file_characters():
    content = "x" * 30000
    context = _chat_workspace_context({"README.md": {"content": content.encode()}}, "修改 README.md 标题")

    assert len(context["provided_files"][0]["content"]) == 30000


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_native_agent_read_limit_allows_30000_file_characters():
    content = "x" * 30001
    result = _run_tool("read_file", {"path": "large.txt"}, {"large.txt": {"content": content.encode()}})

    assert MAX_TOOL_READ_CHARS == 30000
    assert result["content"].startswith("x" * 30000)
    assert result["content"].endswith("\n[文件内容已截断]")


class WorkRuntimeLoggingTest(unittest.TestCase):
    def test_work_chat_logs_metadata_without_response_content_or_validation_traceback(self):
        responses = iter([
            {"success": True, "data": {"choices": [{"message": {"content": '{"answer":"PRIVATE_WORK_RESPONSE_SENTINEL","changes": [}'}}]}},
            {"success": True, "data": {"choices": [{"message": {"content": json.dumps({
                "answer": "已创建 note.md。",
                "changes": [{"path": "note.md", "content": "done"}],
            }, ensure_ascii=False)}}]}},
        ])

        class PlainChatClient:
            model = "default-model"

            def chat(self, messages, **kwargs):
                return next(responses)

        with patch("agent.agent_studio.work_runtime.get_llm_client", return_value=PlainChatClient()), patch(
            "models.manager.config.get_app_config", return_value={}
        ), self.assertLogs("agent.agent_studio.work_runtime", level=logging.INFO) as captured:
            result = run_work_agent(
                {"runtime_engine": "chat"}, [{"role": "user", "content": "创建 note.md"}], {}, request_id="log-test"
            )

        messages = "\n".join(captured.output)
        self.assertEqual(result["answer"], "已创建 note.md。")
        self.assertNotIn("PRIVATE_WORK_RESPONSE_SENTINEL", messages)
        self.assertNotIn("raw response", messages)
        self.assertIn("response_chars", messages)
        validation_logs = [record for record in captured.records if "validation failed" in record.message]
        self.assertTrue(validation_logs)
        self.assertIsNone(validation_logs[0].exc_info)

    def test_work_progress_trace_keeps_ui_progress_without_per_step_info_logs(self):
        progress = []
        trace = WorkProgressTrace("work-log-test", 1, "model-a", on_progress=progress.append)

        with self.assertNoLogs("agent.agent_studio.runtime", level=logging.INFO):
            trace.on_chat_model_start({}, [], run_id="llm-1")
            trace.on_llm_end(None, run_id="llm-1")
            trace.on_tool_start({"name": "read_file"}, "{}", run_id="tool-1", inputs={"path": "README.md"})
            trace.on_tool_end('{"path":"README.md","content":"ok"}', run_id="tool-1")

        self.assertEqual([event["stage"] for event in progress], ["model", "model", "tool", "tool"])


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_work_chat_uses_source_default_prompt_when_no_override_exists():
    observed = {}

    class PlainChatClient:
        model = "default-model"

        def chat(self, messages, **kwargs):
            observed["messages"] = messages
            return {"success": True, "data": {"choices": [{"message": {"content": json.dumps({
                "answer": "完成", "changes": [],
            }, ensure_ascii=False)}}]}}

    with patch("agent.agent_studio.work_runtime.get_llm_client", return_value=PlainChatClient()), patch(
        "models.manager.config.get_app_config", return_value={"agent_studio_chat_prompt": ""}
    ), patch("agent.agent_studio.work_runtime._review_empty_chat_result", return_value=("answer_complete", {"data": {}})):
        run_work_agent({"runtime_engine": "chat"}, [{"role": "user", "content": "检查项目"}], {})

    prompt = observed["messages"][0]["content"]
    assert "纯 Chat 不调用函数或工具" in prompt
    assert "changes 必须至少包含一项可执行操作" in prompt
    assert "tool_calls" not in prompt


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_work_chat_uses_english_prompt_and_runtime_protocol_when_selected():
    observed = {}

    class PlainChatClient:
        model = "default-model"

        def chat(self, messages, **kwargs):
            observed["messages"] = messages
            return {"success": True, "data": {"choices": [{"message": {"content": json.dumps({
                "answer": "Done", "changes": [],
            })}}]}}

    with patch("agent.agent_studio.work_runtime.get_llm_client", return_value=PlainChatClient()), patch(
        "models.manager.config.get_app_config",
        return_value={"agent_studio_chat_prompt": "", "agent_studio_chat_prompt_language": "en"},
    ), patch("agent.agent_studio.work_runtime._review_empty_chat_result", return_value=("answer_complete", {"data": {}})):
        run_work_agent({"runtime_engine": "chat"}, [{"role": "user", "content": "Summarize the project"}], {})

    prompt = observed["messages"][0]["content"]
    assert "You use the pure Chat engine" in prompt
    assert "pure Chat does not call functions or tools" in prompt
    assert "The answer field shown to the user must be written in Chinese" in prompt


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_chat_accepts_create_file_alias_for_new_files():
    class PlainChatClient:
        model = "default-model"

        def chat(self, messages, **kwargs):
            return {"success": True, "data": {"choices": [{"message": {"content": json.dumps({
                "answer": "已创建 app.py。",
                "changes": [{"action": "create_file", "path": "app.py", "content": "print('hello')\n"}],
            }, ensure_ascii=False)}}]}}

    files = {}
    with patch("agent.agent_studio.work_runtime.get_llm_client", return_value=PlainChatClient()):
        result = run_work_agent(
            {"runtime_engine": "chat"},
            [{"role": "user", "content": "帮我生成一个 app.py"}],
            files,
        )

    assert result["answer"] == "已创建 app.py。"
    assert files["app.py"]["content"] == b"print('hello')\n"


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_chat_retries_when_file_creation_request_has_no_changes():
    observed = {"calls": 0}

    class PlainChatClient:
        model = "default-model"

        def chat(self, messages, **kwargs):
            observed["calls"] += 1
            if observed["calls"] == 1:
                content = {"answer": "当前操作中没有 create_file。", "changes": []}
            else:
                content = {
                    "answer": "已创建 app.py。",
                    "changes": [{"action": "write_file", "path": "app.py", "content": "print('hello')\n"}],
                }
            return {"success": True, "data": {"choices": [{"message": {"content": json.dumps(content)}}]}}

    files = {}
    with patch("agent.agent_studio.work_runtime.get_llm_client", return_value=PlainChatClient()), patch(
        "agent.agent_studio.work_runtime._review_empty_chat_result", return_value=("incomplete", {"data": {}})
    ):
        result = run_work_agent(
            {"runtime_engine": "chat"},
            [{"role": "user", "content": "帮我生成一份最小可用的 Flask 项目 demo"}],
            files,
        )

    assert observed["calls"] == 2
    assert result["answer"] == "已创建 app.py。"
    assert files["app.py"]["content"] == b"print('hello')\n"


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_chat_create_file_alias_does_not_overwrite_existing_files():
    from agent.agent_studio.work_runtime import _apply_chat_changes

    files = {"README.md": {"content": b"original\n"}}
    try:
        _apply_chat_changes(
            [{"action": "create_file", "path": "README.md", "content": "replacement\n"}],
            files, {"README.md"},
        )
    except ValueError as exc:
        assert "新文件目标已存在，不能覆盖" in str(exc)
    else:
        raise AssertionError("create_file must not overwrite an existing file")
    assert files["README.md"]["content"] == b"original\n"


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_chat_context_sends_paths_for_file_operations_and_only_relevant_file_bodies():
    from agent.agent_studio.work_runtime import _chat_workspace_context

    files = {
        "README.md": {"content": b"README body"},
        "src/app.py": {"content": b"app body"},
        "notes.md": {"content": "This note mentions 修改文件 but is unrelated.".encode("utf-8")},
    }
    path_context = _chat_workspace_context(files, "把 README.md 重命名为 GUIDE.md")
    assert path_context["context_mode"] == "paths"
    assert path_context["provided_files"] == []
    assert path_context["available_paths"] == ["README.md", "notes.md", "src/app.py"]

    edit_context = _chat_workspace_context(files, "帮我修改文件 README.md 的标题")
    assert edit_context["context_mode"] == "files"
    assert [item["path"] for item in edit_context["provided_files"]] == ["README.md"]


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_chat_context_falls_back_to_small_project_for_nonmatching_implementation_requests():
    files = {
        "index.html": {"content": b"<main>starter</main>"},
        "css/style.css": {"content": b"main { color: black; }"},
        "js/main.js": {"content": b"function start() {}"},
        "js/config.js": {"content": b"const speed = 1;"},
        "README.md": {"content": b"A small browser game."},
    }

    context = _chat_workspace_context(files, "开发一款网页版贪吃蛇游戏")

    assert context["context_mode"] == "files"
    assert {item["path"] for item in context["provided_files"]} == set(files)

    read_only = _chat_workspace_context(files, "只解释如何创建网页游戏，不要修改文件")
    assert read_only["provided_files"] == []

    explicit_implementation = _chat_workspace_context(files, "不要只解释，直接开发一款网页版贪吃蛇游戏")
    assert {item["path"] for item in explicit_implementation["provided_files"]} == set(files)


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_chat_context_decodes_full_text_only_for_ranked_files():
    from agent.agent_studio.workspace import decode_text_file
    from agent.agent_studio.work_runtime import _chat_workspace_context

    files = {
        "README.md": {"content": b"README body"},
        "notes/a.md": {"content": b"unrelated body"},
        "notes/b.md": {"content": b"another unrelated body"},
    }
    with patch("agent.agent_studio.work_runtime.decode_text_file", wraps=decode_text_file) as decode:
        context = _chat_workspace_context(files, "修改 README.md 的标题")

    assert [item["path"] for item in context["provided_files"]] == ["README.md"]
    assert [call.args[0] for call in decode.call_args_list] == ["README.md"]


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_chat_rereads_an_existing_unprovided_target_before_retrying_its_change():
    legacy = "<main>existing project page</main>"
    files = {"index.html": {"content": b"<main>entry page</main>"}, "src/game.html": {"content": legacy.encode()}}
    files.update({f"notes/{index}.md": {"content": f"unrelated note {index}".encode()} for index in range(11)})

    class Client:
        def __init__(self):
            self.calls = []

        def chat(self, messages, **kwargs):
            self.calls.append((messages, kwargs))
            if len(self.calls) == 1:
                value = {"answer": "已更新游戏页面", "changes": [{"path": "src/game.html", "content": "<main>new game</main>"}]}
            else:
                value = {"answer": "已更新游戏页面", "changes": [{
                    "action": "replace_text", "path": "src/game.html", "old_text": legacy,
                    "new_text": "<main>new game</main>", "expected_count": 1,
                }]}
            return {"success": True, "data": {"choices": [{"message": {"content": json.dumps(value)}}]}}

    client = Client()
    with patch("agent.agent_studio.work_runtime.get_llm_client", return_value=client), patch(
        "models.manager.config.get_app_config", return_value={}
    ):
        result = run_work_agent(
            {"runtime_engine": "chat"}, [{"role": "user", "content": "开发一款网页版贪吃蛇游戏"}], files
        )

    assert len(client.calls) == 2
    assert legacy not in str(client.calls[0][0])
    assert legacy in str(client.calls[1][0])
    assert result["metrics"]["retry_count"] == 1
    assert files["src/game.html"]["content"] == b"<main>new game</main>"


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_chat_context_prefix_preserves_the_unicode_search_window():
    from agent.agent_studio.work_runtime import _chat_content_prefix

    content = "🙂" * 7999 + "中文" + "outside search window"
    assert _chat_content_prefix(content.encode("utf-8")) == content[:8000].casefold()


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_ollama_chat_payload_disables_model_reasoning():
    from client.llm_client import TestOllamaLLMClient

    payload = TestOllamaLLMClient()._build_payload([], False, 1, 0, 1)
    assert payload["reasoning_effort"] == "none"


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_work_chat_cannot_overwrite_existing_file_without_reading_it():
    class PlainChatClient:
        model = "default-model"

        def chat(self, messages, stream=False, **kwargs):
            return {"success": True, "data": {"choices": [{"message": {"content": json.dumps({
                "answer": "已修改。",
                "changes": [{"path": "SETTINGS.toml", "content": "secret = true\n"}],
            })}}]}}

    files = {
        "README.md": {"content": b"read me"},
        "settings.toml": {"content": b"x" * 30000},
    }
    original = {path: state["content"] for path, state in files.items()}
    with patch("agent.agent_studio.work_runtime.get_llm_client", return_value=PlainChatClient()), patch(
        "agent.agent_studio.work_runtime.create_chat_model"
    ) as create_chat_model, patch(
        "agent.agent_studio.work_runtime.create_agent"
    ) as create_agent:
        try:
            run_work_agent(
                {"runtime_engine": "chat", "instructions": "谨慎修改"},
                [{"role": "user", "content": "修改 README.md"}],
                files,
            )
            assert False, "chat must not overwrite a file omitted from its context"
        except WorkAgentRuntimeError as exc:
            assert "上下文预算内" in str(exc)

    create_agent.assert_not_called()
    create_chat_model.assert_not_called()
    assert {path: state["content"] for path, state in files.items()} == original




@patch("models.manager.config.get_app_config", new=lambda: {})
def test_work_agent_uses_langchain_agent_engine_and_records_native_tool_calls():
    captured = {}
    files = {}

    class FakeGraph:
        async def ainvoke(self, _input, config):
            handler = config["callbacks"][0]
            handler.on_tool_start({"name": "write_file"}, '{"path":"flask-demo.py"}', run_id="tool-1")
            tool = next(item for item in captured["tools"] if item.name == "write_file")
            output = tool.invoke({
                "path": "flask-demo.py",
                "content": "from flask import Flask\napp = Flask(__name__)\n",
            })
            handler.on_tool_end(output, run_id="tool-1")
            return {"messages": [AIMessage(content="已创建 flask-demo.py。") ]}

    def fake_create_agent(**kwargs):
        captured.update(kwargs)
        return FakeGraph()

    with patch("agent.agent_studio.work_runtime.create_chat_model", return_value=object()), patch(
        "agent.agent_studio.work_runtime.create_agent", side_effect=fake_create_agent
    ):
        result = run_work_agent(
            {"runtime_engine": "agent", "instructions": "按需创建项目文件"},
            [{"role": "user", "content": "创建 Flask 示例"}],
            files,
            request_id="agent-engine-test",
        )

    assert result["answer"] == "已创建 flask-demo.py。"
    assert {item.name for item in captured["tools"]} == {"list_files", "search_files", "read_file", "write_file", "generate_document", "generate_spreadsheet"} | WORKSPACE_OPERATIONS
    assert captured["name"] == "jxai_agent_studio_work"
    assert result["trace"][0]["tool"] == "write_file"
    assert result["trace"][0]["status"] == "completed"
    assert files["flask-demo.py"]["content"] == b"from flask import Flask\napp = Flask(__name__)\n"


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_workspace_rejects_paths_outside_or_sensitive_to_the_uploaded_project():
    for path in ("../outside.txt", ".env", "config/.env.production", "id_rsa", "node_modules/pkg/index.js"):
        try:
            validate_project_path(path)
            assert False, f"unsafe workspace path should fail: {path}"
        except ValueError:
            pass


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_agent_document_tools_generate_real_files_and_reject_fake_binary_text():
    import io
    from docx import Document
    from openpyxl import load_workbook
    from pypdf import PdfReader

    files = {}
    tools = {item.name: item for item in build_work_agent_tools(files)}
    for suffix in ('docx', 'md', 'pdf'):
        result = json.loads(tools['generate_document'].invoke({'path': f'报告.{suffix}', 'content': '# 中文报告\n正文'}))
        assert result['status'] == 'written'
    for suffix in ('xlsx', 'csv'):
        result = json.loads(tools['generate_spreadsheet'].invoke({'path': f'数据.{suffix}', 'rows_json': '[["名称","金额"],["项目",100]]'}))
        assert result['status'] == 'written'
    assert Document(io.BytesIO(files['报告.docx']['content'])).paragraphs[0].text == '中文报告'
    assert '中文报告' in PdfReader(io.BytesIO(files['报告.pdf']['content'])).pages[0].extract_text()
    book = load_workbook(io.BytesIO(files['数据.xlsx']['content']))
    assert book.active['B2'].value == 100
    book.close()
    assert 'error' in json.loads(tools['write_file'].invoke({'path': 'fake.pdf', 'content': 'not a pdf'}))
    assert 'fake.pdf' not in files
    assert json.loads(tools['search_files'].invoke({'query': '中文'}))['matches'][0]['path'] == '报告.md'


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_chat_generates_binary_files_and_skips_them_in_later_context():
    from agent.agent_studio.work_runtime import _chat_workspace_context, _apply_chat_changes

    files = {}

    class ChatClient:
        def chat(self, messages, **kwargs):
            return {'success': True, 'data': {'choices': [{'message': {'content': json.dumps({
                'answer': '已生成文件。', 'changes': [
                    {'path': 'report.pdf', 'content': '# 中文报告\n正文'},
                    {'path': 'report.docx', 'content': '# 中文报告\n正文'},
                    {'path': 'report.md', 'content': '# 中文报告\n正文'},
                    {'path': 'table.xlsx', 'rows': [['名称', '金额'], ['测试', 100]]},
                    {'path': 'table.csv', 'rows': [{'名称': '=1+1', '金额': 100}]},
                ],
            }, ensure_ascii=False)}}]}}

    with patch('agent.agent_studio.work_runtime.get_llm_client', return_value=ChatClient()):
        result = run_work_agent({'runtime_engine': 'chat'}, [{'role': 'user', 'content': '生成五种格式'}], files)
    assert len(result['trace']) == 5
    assert files['report.pdf']['content'].startswith(b'%PDF-')
    assert files['table.xlsx']['content'].startswith(b'PK')
    assert "'=1+1" in files['table.csv']['content'].decode('utf-8-sig')
    context = _chat_workspace_context(files, '继续生成')
    assert set(context['binary_files']) == {'report.pdf', 'report.docx', 'table.xlsx'}
    assert {item['path'] for item in context['provided_files']} == {'report.md', 'table.csv'}
    before = {path: item['content'] for path, item in files.items()}
    try:
        _apply_chat_changes([{'path': 'new.md', 'content': 'new'}, {'path': 'table.xlsx', 'rows': [[1]]}], files, set())
    except ValueError:
        pass
    else:
        raise AssertionError('unread binary file must not be overwritten')
    assert {path: item['content'] for path, item in files.items()} == before


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_chat_accepts_legacy_text_actions_for_document_generation():
    from agent.agent_studio.work_runtime import _parse_chat_file_result, _apply_chat_changes

    raw = '\n'.join(json.dumps(item, ensure_ascii=False) for item in [
        {'action': 'tool', 'tool': 'generate_spreadsheet', 'arguments': {'path': 'data.xlsx', 'rows_json': '[["中文", 1]]'}},
        {'action': 'generate_document', 'path': 'report.pdf', 'content': '中文报告'},
        {'action': 'final', 'answer': '完成'},
    ])
    answer, changes = _parse_chat_file_result(raw)
    files = {}
    _apply_chat_changes(changes, files, set())
    assert answer == '完成'
    assert files['data.xlsx']['content'].startswith(b'PK')
    assert files['report.pdf']['content'].startswith(b'%PDF-')


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_chat_stop_after_model_call_discards_uncommitted_file_changes():
    cancel_event = threading.Event()
    files = WorkspaceFiles({"README.md": {"content": b"original", "base_content": b"original"}})

    class Client:
        def chat(self, **_kwargs):
            cancel_event.set()
            return {"success": True, "data": {"choices": [{"message": {"content": json.dumps({
                "answer": "已修改", "changes": [{"path": "README.md", "content": "replacement"}],
            })}}]}}

    with patch("agent.agent_studio.work_runtime.get_llm_client", return_value=Client()), patch(
        "models.manager.config.get_app_config", return_value={},
    ):
        try:
            run_work_agent({"runtime_engine": "chat"}, [{"role": "user", "content": "修改 README"}],
                           files, cancel_event=cancel_event)
        except WorkAgentCancelled as exc:
            assert "未保存" in str(exc)
        else:
            raise AssertionError("a stopped work run must not apply file changes")

    assert files["README.md"]["content"] == b"original"


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_chat_creates_root_text_file_from_plain_body_in_one_call():
    body = '春山听雨\n\t春雨入青山，\n清风过竹间。\n“引号”与\\保留。\n'
    cases = [
        ("写一首古诗，放到txt文件里面存到根目录", "古诗.txt"),
        ("写一份关于部署的说明，保存为部署说明.md", "部署说明.md"),
    ]
    for question, path in cases:
        files = WorkspaceFiles({"README.md": {"content": b"unrelated workspace text"}})
        with patch("agent.agent_studio.work_runtime.get_llm_client") as factory:
            client = factory.return_value
            client.chat.return_value = {"success": True, "data": {"choices": [{
                "message": {"content": body}, "finish_reason": "stop",
            }]}}
            result = run_work_agent({"runtime_engine": "chat"}, [{"role": "user", "content": question}], files)

        client.chat.assert_called_once()
        request = client.chat.call_args.kwargs
        assert not request.get("tools")
        assert "只输出文件正文" in request["messages"][0]["content"]
        assert not any("unrelated workspace text" in message["content"] for message in request["messages"])
        assert files[path]["content"] == body.encode("utf-8")
        assert path in result["answer"] and result["metrics"]["retry_count"] == 0


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_chat_root_text_creation_rejects_conflicts_before_model_call():
    for files in (
        WorkspaceFiles({"poem.TXT": {"content": b"original"}}),
        WorkspaceFiles(directories={"poem.txt"}),
    ):
        with patch("agent.agent_studio.work_runtime.get_llm_client") as factory:
            try:
                run_work_agent({"runtime_engine": "chat"}, [
                    {"role": "user", "content": "写一首古诗，保存为poem.txt"},
                ], files)
            except WorkAgentRuntimeError as exc:
                assert "目标路径已存在" in str(exc)
            else:
                raise AssertionError("creation must reject an existing file or directory")
            factory.return_value.chat.assert_not_called()
            assert "poem.txt" not in files


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_chat_root_text_creation_does_not_write_incomplete_model_output():
    cases = [
        ("length", {"content": "春雨入"}),
        ("stop", {"content": " \n"}),
        ("tool_calls", {"content": "", "tool_calls": [{"id": "one"}]}),
    ]
    for finish_reason, message in cases:
        files = WorkspaceFiles()
        with patch("agent.agent_studio.work_runtime.get_llm_client") as factory:
            factory.return_value.chat.return_value = {"success": True, "data": {"choices": [{
                "message": message, "finish_reason": finish_reason,
            }]}}
            try:
                run_work_agent({"runtime_engine": "chat"}, [
                    {"role": "user", "content": "写一首古诗，保存为poem.txt"},
                ], files)
            except WorkAgentRuntimeError as exc:
                assert "未保存" in str(exc)
            else:
                raise AssertionError("incomplete generation must not write a file")
            factory.return_value.chat.assert_called_once()
        assert not files


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_chat_text_requests_with_attachments_references_or_extra_operations_keep_change_protocol():
    cases = [
        {"content": "写一份说明，保存为guide.md", "attachment_context": "附件证据"},
        {"content": "写一份关于 @README.md 的说明，保存为guide.md"},
        {"content": "写一首古诗，保存为poem.txt，并修改 README.md"},
    ]
    for request in cases:
        with patch("agent.agent_studio.work_runtime.get_llm_client") as factory:
            factory.return_value.chat.return_value = {"success": True, "data": {"choices": [{
                "message": {"content": '{"answer":"完成","changes":[{"path":"result.txt","content":"正文"}]}'},
                "finish_reason": "stop",
            }]}}
            files = {"README.md": {"content": b"workspace reference"}}
            run_work_agent({"runtime_engine": "chat"}, [{"role": "user", **request}], files)
            system_prompt = factory.return_value.chat.call_args.kwargs["messages"][0]["content"]
            assert "answer 和 changes" in system_prompt
            assert set(files) == {"README.md", "result.txt"}


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_agent_stop_prevents_next_workspace_tool_call():
    cancel_event = threading.Event()
    files = {"README.md": {"content": b"original", "base_content": b"original"}}
    captured = {}

    class FakeGraph:
        async def ainvoke(self, _input, config):
            cancel_event.set()
            tool = next(item for item in captured["tools"] if item.name == "write_file")
            return {"messages": [tool.invoke({"path": "README.md", "content": "replacement"})]}

    def fake_create_agent(**kwargs):
        captured.update(kwargs)
        return FakeGraph()

    with patch("agent.agent_studio.work_runtime.create_chat_model", return_value=object()), patch(
        "agent.agent_studio.work_runtime.create_agent", side_effect=fake_create_agent,
    ):
        try:
            run_work_agent({"runtime_engine": "agent"}, [{"role": "user", "content": "修改 README"}],
                           files, cancel_event=cancel_event)
        except WorkAgentCancelled:
            pass
        else:
            raise AssertionError("a stopped run must not execute the next file tool")

    assert files["README.md"]["content"] == b"original"

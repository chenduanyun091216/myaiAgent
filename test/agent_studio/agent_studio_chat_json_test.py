import json
import html
from unittest.mock import patch

from agent.agent_studio.work_runtime import _parse_chat_file_result, run_work_agent


def test_chat_escapes_literal_control_characters_without_changing_file_content():
    content = '中文\n第二行\r\n\t缩进' + ''.join(chr(value) for value in range(32))
    raw = '{"answer":"已创建\n文件","changes":[{"path":"a.md","content":"' + content + '"}]}'
    answer, changes = _parse_chat_file_result(raw)
    assert answer == '已创建\n文件'
    assert changes == [{"path": "a.md", "content": content}]
    # Already escaped newlines, quotes and backslashes must retain their meaning.
    escaped = {'answer': '完成', 'changes': [{'path': 'a.md', 'content': '\\n\n"quoted"\\'}]}
    assert _parse_chat_file_result(json.dumps(escaped)) == (escaped['answer'], escaped['changes'])


def test_chat_control_character_repair_completes_without_retry():
    class Client:
        calls = 0

        def chat(self, **kwargs):
            self.calls += 1
            raw = '{"answer":"完成","changes":[{"path":"a.md","content":"第一行\n第二行\t缩进"}]}'
            return {"success": True, "data": {"choices": [{"message": {"content": raw}, "finish_reason": "stop"}]}}

    client, files = Client(), {}
    with patch("agent.agent_studio.work_runtime.get_llm_client", return_value=client), patch(
        "models.manager.config.get_app_config", return_value={}
    ):
        result = run_work_agent({"runtime_engine": "chat"}, [{"role": "user", "content": "创建文件"}], files)
    assert client.calls == 1
    assert result["metrics"]["retry_count"] == 0
    assert files['a.md']['content'] == '第一行\n第二行\t缩进'.encode('utf-8')


def test_chat_repairs_wrappers_comments_and_trailing_commas_without_changing_content():
    content = 'https://example.test/a // comment /* literal */ ,} ```json 中文'
    raw = '\ufeff说明\n```json\n{"answer":"完成",/* note */"changes":[{"path":"a.md","content":' + json.dumps(content) + ',},],}\n```'
    answer, changes = _parse_chat_file_result(raw)
    assert answer == "完成"
    assert changes == [{"path": "a.md", "content": content}]


def test_chat_does_not_treat_nested_changes_as_a_top_level_envelope():
    raw = json.dumps({"wrapper": {"answer": "完成", "changes": []}})
    try:
        _parse_chat_file_result(raw)
    except ValueError:
        pass
    else:
        raise AssertionError("不能把嵌套对象当作变更协议")


def test_chat_rejects_multiple_envelopes_including_outside_a_fence():
    raw = '```json\n{"answer":"one","changes":[]}\n```\n{"answer":"two","changes":[]}'
    try:
        _parse_chat_file_result(raw)
    except ValueError as exc:
        assert "多个" in str(exc)
    else:
        raise AssertionError("不能静默选择第一个变更对象")


def test_chat_logs_structural_diagnostics_and_retries_type_error_without_body():
    class Client:
        calls = 0

        def chat(self, messages, **kwargs):
            self.calls += 1
            raw = '{"answer":"PRIVATE_RESPONSE","changes":{}}' if self.calls == 1 else '{"answer":"完成","changes":[]}'
            return {"success": True, "data": {"choices": [{"message": {"content": raw}, "finish_reason": "stop"}]}}

    client = Client()
    with patch("agent.agent_studio.work_runtime.get_llm_client", return_value=client), patch(
        "models.manager.config.get_app_config", return_value={}
    ), patch("agent.agent_studio.work_runtime.logger.warning") as warning, patch("agent.agent_studio.work_runtime._review_empty_chat_result", return_value=("answer_complete", {"data": {}})):
        result = run_work_agent({"runtime_engine": "chat"}, [{"role": "user", "content": "你好"}], {})
    assert result["answer"] == "完成"
    assert client.calls == 2
    logged = str(warning.call_args_list)
    assert "PRIVATE_RESPONSE" not in logged
    assert "finish_reason" in logged and "dict" in logged


def test_chat_rejects_invalid_escapes_truncation_and_wrong_field_types():
    for raw, reason in [
        ('普通说明，没有执行文件操作', '没有找到'),
        ('{"answer":"bad\\q","changes":[]}', 'JSON 语法错误'),
        ('{"answer":"unfinished","changes":[', '未闭合'),
        ('{"answer":123,"changes":[]}', '实际类型'),
        ('{"answer":"ok","changes":{}}', '实际类型'),
        ('{"broken":INVALID,"payload":{"answer":"done","changes":[]}}', 'JSON 语法错误'),
    ]:
        try:
            _parse_chat_file_result(raw)
        except ValueError as exc:
            assert reason in str(exc), str(exc)
        else:
            raise AssertionError("不能猜测不完整变更或强制转换字段类型")


def test_chat_retries_once_with_a_narrower_request_when_output_limit_is_reached():
    class Client:
        messages = []
        request_kwargs = []

        def chat(self, messages, **kwargs):
            self.messages.append(list(messages))
            self.request_kwargs.append(kwargs)
            content = '{"answer":"done","changes":[{"path":"private.md","content":"PRIVATE_CONTENT"}]}'
            return {"success": True, "data": {"choices": [{"message": {"content": content}, "finish_reason": "length"}]}}

    client, files = Client(), {}
    with patch("agent.agent_studio.work_runtime.get_llm_client", return_value=client), patch(
        "models.manager.config.get_app_config", return_value={}
    ), patch("agent.agent_studio.work_runtime.logger.warning") as warning:
        try:
            run_work_agent({"runtime_engine": "chat"}, [{"role": "user", "content": "创建文件"}], files)
        except Exception as exc:
            from agent.agent_studio.work_runtime import WorkAgentRuntimeError
            assert isinstance(exc, WorkAgentRuntimeError)
        else:
            raise AssertionError("截断响应不应执行")
    assert not files
    assert len(client.messages) == 2
    assert client.request_kwargs[0]["max_tokens"] == 8192
    assert client.request_kwargs[1]["max_tokens"] == 4096
    assert "上次响应达到输出上限" in client.messages[1][-1]["content"]
    assert "PRIVATE_CONTENT" not in str(warning.call_args_list)
def test_chat_accepts_html_wrappers_without_corrupting_document_content():
    content = '<div>https://example.test &lt;script&gt; // literal</div><br>\n<style>.x { color: red; }</style>'
    envelope = {"answer": "完成", "changes": [{"path": "page.html", "content": content}]}
    raw = json.dumps(envelope, ensure_ascii=False)
    for wrapped in [
        '<pre><code>' + raw + '</code></pre>',
        '<style>.result { color: red; }</style><pre>' + raw + '</pre>',
        'Reference https://example.test ' + raw,
        '<pre>' + html.escape(raw) + '</pre>',
        '<pre>' + raw.replace('{"answer"', '{<br>"answer"', 1) + '</pre>',
    ]:
        assert _parse_chat_file_result(wrapped) == (envelope['answer'], envelope['changes'])


def test_chat_rejects_ambiguous_keys_hidden_objects_and_mixed_protocols():
    envelope = '{"answer":"done","changes":[]}'
    for raw in [
        '<!--' + envelope + '-->',
        '<script>' + envelope + '</script>',
        '{"answer":"done","changes":[],"changes":[]}',
        '{"answer":"done","changes":[{"path":"a","path":"b","content":"x"}]}',
        envelope + '\n{"action":"final","answer":"other"}',
        '{"action":"final","answer":123}',
        '{"action":"final","answer":"one"}\n{"action":"final","answer":"two"}',
        '{"answer":"done","changes":[],"value":NaN}',
        '<pre>' + envelope,
        '<pre>' + html.escape(envelope) + '</pre>\n' + envelope,
    ]:
        try:
            _parse_chat_file_result(raw)
        except ValueError:
            pass
        else:
            raise AssertionError('必须拒绝隐藏或有歧义的执行协议')


def test_chat_html_wrapper_writes_exact_document_bytes_in_one_model_call():
    content = '<html><style>.x { color: red; }</style><p>&lt;script&gt;</p>\n<!-- comment --><br></html>'
    envelope = {"answer": "完成", "changes": [{"path": "page.html", "content": content}]}

    class Client:
        calls = 0

        def chat(self, **kwargs):
            self.calls += 1
            raw = '<style>.output { display: block; }</style><pre><code>' + html.escape(json.dumps(envelope)) + '</code></pre>'
            return {"success": True, "data": {"choices": [{"message": {"content": raw}, "finish_reason": "stop"}]}}

    client, files = Client(), {}
    with patch("agent.agent_studio.work_runtime.get_llm_client", return_value=client), patch(
        "models.manager.config.get_app_config", return_value={}
    ):
        result = run_work_agent({"runtime_engine": "chat"}, [{"role": "user", "content": "创建HTML文件"}], files)
    assert client.calls == 1 and result['metrics']['retry_count'] == 0
    assert files['page.html']['content'] == content.encode('utf-8')

def test_develop_browser_game_cannot_succeed_with_only_a_promise():
    class Client:
        calls = 0

        def chat(self, **kwargs):
            self.calls += 1
            return {"success": True, "data": {"choices": [{"message": {"content": json.dumps({
                "answer": "已了解需求，将创建一个简单的网页版贪吃蛇游戏。", "changes": []})}}]}}

    from agent.agent_studio.work_runtime import WorkAgentRuntimeError
    client, files = Client(), {}
    with patch("agent.agent_studio.work_runtime.get_llm_client", return_value=client), patch(
        "models.manager.config.get_app_config", return_value={}
    ), patch("agent.agent_studio.work_runtime._review_empty_chat_result", return_value=("incomplete", {"data": {}})):
        try:
            run_work_agent({"runtime_engine": "chat"}, [{"role": "user", "content": "开发一款网页版贪吃蛇游戏"}], files)
        except WorkAgentRuntimeError:
            pass
        else:
            raise AssertionError("开发请求不能把空操作承诺保存为成功")
    assert client.calls == 3 and not files


def test_develop_browser_game_retries_promise_then_saves_actual_file():
    class Client:
        calls = 0

        def chat(self, messages, **kwargs):
            self.calls += 1
            value = {"answer": "将创建网页版贪吃蛇游戏", "changes": []} if self.calls == 1 else {
                "answer": "已创建 index.html", "changes": [{"action": "write_file", "path": "index.html", "content": "<!doctype html><canvas></canvas>"}]}
            return {"success": True, "data": {"choices": [{"message": {"content": json.dumps(value)}}]}}

    client, files = Client(), {}
    with patch("agent.agent_studio.work_runtime.get_llm_client", return_value=client), patch(
        "models.manager.config.get_app_config", return_value={}
    ), patch("agent.agent_studio.work_runtime._review_empty_chat_result", return_value=("incomplete", {"data": {}})):
        result = run_work_agent({"runtime_engine": "chat"}, [{"role": "user", "content": "开发一款网页版贪吃蛇游戏"}], files)
    assert client.calls == 2
    assert result['metrics']['retry_count'] == 1
    assert files['index.html']['content'] == b'<!doctype html><canvas></canvas>'


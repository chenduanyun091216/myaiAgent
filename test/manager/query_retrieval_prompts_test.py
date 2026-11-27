from agent.agent_toolkit.prompts import _CHECKER_PROMPT, _FINAL_PROMPT, _SYSTEM_PROMPT
from models.chat import query_prompts
from models.manager import config as manager_config


def test_default_registry_covers_every_query_retrieval_prompt_node():
    defaults = query_prompts.get_default_query_retrieval_prompts()

    assert set(defaults) == {
        "toolkit_decision",
        "toolkit_checker",
        "toolkit_checker_system",
        "toolkit_final",
        "toolkit_final_system",
        "agent_system",
        "agent_checker",
        "conversation_rewrite",
        "evidence_selector",
        "rag_answer_system",
        "nl2sql_keywords",
        "nl2sql_retrieval",
        "nl2sql_topic",
        "nl2sql_decision",
        "nl2sql_checker_system",
        "nl2sql_checker",
        "nl2sql_coverage",
        "nl2sql_knowledge",
    }
    assert defaults["toolkit_decision"] == _SYSTEM_PROMPT
    assert defaults["toolkit_checker"] != _CHECKER_PROMPT
    assert "请仔细检查上面的 MySQL 5.7 查询" in defaults["toolkit_checker"]
    assert "严谨的 MySQL 5.7 查询检查助手" in defaults["toolkit_checker_system"]
    assert "请仔细检查上面的 {dialect} 查询" in defaults["agent_checker"]
    assert "{query}" in defaults["agent_checker"]
    assert defaults["toolkit_final"] == _FINAL_PROMPT
    assert "互不依赖的查询可在同一轮执行" in defaults["toolkit_decision"]
    assert "不得为了“更详细”统计无关表或字段" not in defaults["toolkit_decision"]
    assert "并发" not in defaults["toolkit_decision"]
    assert "并行" not in defaults["toolkit_decision"]
    assert "并行" not in defaults["agent_system"]


def test_english_prompt_defaults_cover_every_node_and_keep_runtime_variables():
    chinese = query_prompts.get_default_query_retrieval_prompts()
    english = query_prompts.get_default_query_retrieval_prompts("en")

    assert set(english) == set(chinese)
    assert english["toolkit_checker"] == _CHECKER_PROMPT
    assert english["agent_checker"] != chinese["agent_checker"]
    assert "meticulous MySQL 5.7 query checker" in english["toolkit_checker_system"]
    assert "Double check the {dialect} query above" in english["agent_checker"]
    assert english["toolkit_decision"] != chinese["toolkit_decision"]
    assert english["agent_system"] != chinese["agent_system"]
    assert "final answer shown to the user must be in Chinese" in english["toolkit_final_system"]
    assert "Answer in Chinese Markdown." in english["agent_system"]
    assert "<complete_schema>" in english['nl2sql_decision']
    assert "final answer to the user, write it in Chinese" in english["rag_answer_system"]
    normalized = manager_config._normalize_app_config(
        dict(manager_config._FIELDS),
        {"query_retrieval_prompts": english},
    )
    assert normalized["query_retrieval_prompts"] == english


def test_default_prompt_templates_pass_runtime_config_validation():
    defaults = query_prompts.get_default_query_retrieval_prompts()
    normalized = manager_config._normalize_app_config(
        dict(manager_config._FIELDS),
        {"query_retrieval_prompts": defaults},
    )

    assert normalized["query_retrieval_prompts"] == defaults
    assert normalized["query_retrieval_log_prompts"] is False


def test_prompt_logging_is_disabled_by_default_and_logs_complete_messages_when_enabled():
    import logging

    class CaptureHandler(logging.Handler):
        def __init__(self):
            super().__init__()
            self.messages = []

        def emit(self, record):
            self.messages.append(record.getMessage())

    original = manager_config.get_app_config
    prompt_logger = logging.getLogger("models.chat.query_prompts")
    original_level = prompt_logger.level
    handler = CaptureHandler()
    prompt_logger.setLevel(logging.INFO)
    prompt_logger.addHandler(handler)
    messages = [{"role": "system", "content": "完整系统提示"}, {"role": "user", "content": "用户问题"}]
    try:
        manager_config.get_app_config = lambda: {}
        query_prompts.log_query_retrieval_prompt("test_node", messages)
        assert handler.messages == []
        manager_config.get_app_config = lambda: {"query_retrieval_log_prompts": True}
        query_prompts.log_query_retrieval_prompt("test_node", messages)
    finally:
        prompt_logger.removeHandler(handler)
        prompt_logger.setLevel(original_level)
        manager_config.get_app_config = original

    assert len(handler.messages) == 1
    assert "完整系统提示" in handler.messages[0]
    assert "用户问题" in handler.messages[0]


def test_query_prompt_overrides_resolve_and_empty_map_restores_code_defaults():
    original = manager_config.get_app_config
    defaults = query_prompts.get_default_query_retrieval_prompts()
    try:
        manager_config.get_app_config = lambda: {
            "query_retrieval_prompts": {"toolkit_decision": "custom {top_k} {tables} {schema}"}
        }
        effective = query_prompts.get_query_retrieval_prompt("toolkit_decision")
        assert effective.startswith("custom ")
        assert "Required SQL target: MySQL 5.7" in effective
        assert effective.format(top_k=10, tables="t", schema="id").startswith("custom 10 t id")
        assert query_prompts.get_query_retrieval_prompt("toolkit_checker") == defaults["toolkit_checker"]
        manager_config.get_app_config = lambda: {"query_retrieval_prompts": {}}
        assert query_prompts.get_query_retrieval_prompt("toolkit_decision") == defaults["toolkit_decision"]
    finally:
        manager_config.get_app_config = original


def test_prompt_override_rejects_missing_variables_unknown_nodes_and_oversized_text():
    invalid_prompts = (
        {"toolkit_decision": "missing placeholders"},
        {"nl2sql_decision": "missing placeholders"},
        {"nl2sql_checker": "missing query"},
        {"not_a_prompt_node": "custom"},
        {"rag_answer_system": "x" * 50001},
    )
    for prompts in invalid_prompts:
        try:
            manager_config._normalize_app_config(
                dict(manager_config._FIELDS),
                {"query_retrieval_prompts": prompts},
            )
        except ValueError:
            continue
        raise AssertionError(f"expected invalid prompt override to fail: {list(prompts)}")


def test_nl2sql_overrides_are_isolated_to_the_selected_runner():
    from unittest.mock import patch

    overrides = {'toolkit_decision': 'Toolkit {top_k} {tables} {schema}',
                 'nl2sql_decision': 'NL2SQL {top_k} {tables} {schema}',
                 'nl2sql_coverage': 'NL2SQL coverage'}
    with patch.object(manager_config, 'get_app_config', return_value={'query_retrieval_prompts': overrides}):
        assert query_prompts.get_query_retrieval_prompt('toolkit_decision').startswith('Toolkit ')
        with query_prompts.use_nl2sql_prompts(overrides):
            assert query_prompts.get_query_retrieval_prompt('toolkit_decision').startswith('NL2SQL ')
            assert 'MySQL 5.7' in query_prompts.get_nl2sql_prompt('nl2sql_decision')
            assert query_prompts.get_nl2sql_prompt('nl2sql_coverage') == 'NL2SQL coverage'
        assert query_prompts.get_query_retrieval_prompt('toolkit_decision').startswith('Toolkit ')


if __name__ == "__main__":
    for name, test in sorted(globals().items()):
        if name.startswith("test_") and callable(test):
            test()
    print("PASS query retrieval prompt registry and config validation")

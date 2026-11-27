from unittest.mock import patch
import asyncio

from models.chat.search_evidence import choose_search_evidence, requires_verified_sql_query
from models.manager import config as manager_config


def test_context_follow_up_requires_recent_verified_sql_fact():
    history = [
        {"role": "assistant", "sql_stats": {"has_data": True}},
        {"role": "user", "content": "继续"},
    ]
    assert requires_verified_sql_query(history, {"requires_context": True}, 1)
    assert not requires_verified_sql_query(history, {"requires_context": False}, 1)
    assert not requires_verified_sql_query(
        [{"role": "assistant", "sql_stats": {"has_data": False}}],
        {"requires_context": True}, 1,
    )


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_choose_search_evidence_preserves_prompt_and_valid_choice():
    class Client:
        async def achat(self, messages, **kwargs):
            assert "知识检索结果：\n1. RAG 事实" in messages[0]["content"]
            assert kwargs == {"stream": False, "use_cache": False}
            return {"data": {"choices": [{"message": {"content": "SQL"}}]}}

    result = asyncio.run(choose_search_evidence(
        Client(), "问题", "SQL 事实", [{"document": "RAG 事实"}],
        lambda _hits: ["1. RAG 事实"],
    ))
    assert result == "sql"


def test_choose_search_evidence_uses_runtime_prompt_override():
    original = manager_config.get_app_config
    manager_config.get_app_config = lambda: {
        "query_retrieval_prompts": {
            "evidence_selector": "选证据：{question}|{sql_answer}|{rag_lines}"
        }
    }

    class Client:
        async def achat(self, messages, **_kwargs):
            assert messages[0]["content"] == "选证据：问题|SQL 事实|1. 文档事实"
            return {"data": {"choices": [{"message": {"content": "both"}}]}}

    try:
        result = asyncio.run(choose_search_evidence(
            Client(), "问题", "SQL 事实", [{"document": "文档事实"}],
            lambda _hits: ["1. 文档事实"],
        ))
    finally:
        manager_config.get_app_config = original
    assert result == "both"


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_choose_search_evidence_falls_back_to_both_for_invalid_or_failed_choice():
    class InvalidClient:
        async def achat(self, **_kwargs):
            return {"data": {"choices": [{"message": {"content": "unknown"}}]}}

    class FailedClient:
        async def achat(self, **_kwargs):
            raise RuntimeError("upstream failed")

    args = ("问题", "SQL 事实", [], lambda _hits: [])
    assert asyncio.run(choose_search_evidence(InvalidClient(), *args)) == "both"
    assert asyncio.run(choose_search_evidence(FailedClient(), *args)) == "both"

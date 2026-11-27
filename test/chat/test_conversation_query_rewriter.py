from unittest.mock import patch
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from models.chat.query_rewriter import rewrite_conversation_query


class FakeClient:
    def __init__(self, content=None, success=True):
        self.content = content
        self.success = success
        self.calls = []

    async def achat(self, **kwargs):
        self.calls.append(kwargs)
        if not self.success:
            return {"success": False, "error": "upstream failed", "data": None}
        return {
            "success": True,
            "data": {"choices": [{"message": {"content": self.content}}]},
        }


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_no_history_skips_rewriter():
    client = FakeClient()
    result = asyncio.run(rewrite_conversation_query("查询九江停电次数", [], client))

    assert result["standalone_query"] == "查询九江停电次数"
    assert result["status"] == "no_history"
    assert client.calls == []


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_independent_question_must_remain_unchanged():
    client = FakeClient(
        '{"requires_context":false,"standalone_query":"被错误改写的问题","confidence":0.99}'
    )
    history = [
        {"role": "user", "content": "查询南昌八月份数据"},
        {"role": "assistant", "content": "历史回答"},
    ]

    result = asyncio.run(rewrite_conversation_query("查询九江九月份数据", history, client))

    assert result["standalone_query"] == "查询九江九月份数据"
    assert result["requires_context"] is False
    assert result["status"] == "independent"


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_contextual_question_is_rewritten_from_bounded_history():
    client = FakeClient(
        '```json\n{"requires_context":true,"standalone_query":"查询九江公司员工的年龄分布",'
        '"confidence":0.94}\n```'
    )
    history = [
        {"role": "system", "content": "九江公司员工是当前讨论对象"},
        {"role": "user", "content": "查询九江公司员工"},
        {"role": "assistant", "content": "共查询到若干员工"},
        {"role": "user", "content": "他们的年龄分布呢"},
    ]

    result = asyncio.run(rewrite_conversation_query("他们的年龄分布呢", history, client))

    assert result["standalone_query"] == "查询九江公司员工的年龄分布"
    assert result["requires_context"] is True
    assert result["status"] == "rewritten"
    request_text = client.calls[0]["messages"][-1]["content"]
    assert "查询九江公司员工" in request_text
    assert "共查询到若干员工" in request_text
    assert "九江公司员工是当前讨论对象" in request_text
    assert "history_summary" in request_text


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_rewrite_cannot_drop_explicit_numbers_from_current_question():
    client = FakeClient(
        '{"requires_context":true,"standalone_query":"查询九江公司停电数据","confidence":0.98}'
    )
    history = [{"role": "user", "content": "查询九江公司停电情况"}]

    result = asyncio.run(rewrite_conversation_query("其中2026年8月的数据呢", history, client))

    assert result["standalone_query"] == "其中2026年8月的数据呢"
    assert result["status"] == "validation_failed"


@patch("models.manager.config.get_app_config", new=lambda: {})
def test_invalid_or_failed_rewrite_falls_back_to_original_question():
    history = [{"role": "user", "content": "查询九江公司员工"}]
    malformed = asyncio.run(
        rewrite_conversation_query("年龄分布呢", history, FakeClient("not json"))
    )
    failed = asyncio.run(
        rewrite_conversation_query("年龄分布呢", history, FakeClient(success=False))
    )

    assert malformed["standalone_query"] == "年龄分布呢"
    assert malformed["status"] == "invalid_response"
    assert failed["standalone_query"] == "年龄分布呢"
    assert failed["status"] == "upstream_failed"


if __name__ == "__main__":
    test_no_history_skips_rewriter()
    test_independent_question_must_remain_unchanged()
    test_contextual_question_is_rewritten_from_bounded_history()
    test_rewrite_cannot_drop_explicit_numbers_from_current_question()
    test_invalid_or_failed_rewrite_falls_back_to_original_question()
    print("conversation query rewriter tests passed")

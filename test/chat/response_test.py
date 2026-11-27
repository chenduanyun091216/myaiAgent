from models.chat.response import build_chat_response_data


def _build(**overrides):
    values = {
        "assistant_content": "答案",
        "result": {"success": True, "from_cache": True},
        "session_id": "s1",
        "message_count": 2,
        "search_error": False,
        "sql_answer": None,
        "no_search_result": False,
        "search_evidence_source": None,
        "injected_content": None,
        "rag_references": [],
        "attachments": [],
        "sql_stats": {"status": "skipped"},
        "rag_stats": {"status": "skipped"},
        "query_rewrite_stats": {"status": "skipped"},
        "generation_stats": {"status": "ok"},
        "total_ms": 12,
    }
    values.update(overrides)
    return build_chat_response_data(**values)


def test_build_chat_response_preserves_llm_payload_and_stats():
    response = _build()
    assert response == {
        "success": True,
        "content": "答案",
        "error": None,
        "from_cache": True,
        "session_id": "s1",
        "message_count": 2,
        "route": "llm",
        "rag_references": [],
        "attachments": [],
        "stats": {
            "query_rewrite": {"status": "skipped"},
            "sql": {"status": "skipped"},
            "rag": {"status": "skipped"},
            "generation": {"status": "ok"},
            "total_ms": 12,
        },
    }


def test_build_chat_response_keeps_search_failure_and_route_precedence():
    response = _build(
        assistant_content="这次查询没能完成，请稍后再试。",
        result={"success": False, "error": "timeout"},
        search_error=True,
        sql_answer="已验证事实",
        no_search_result=True,
        search_evidence_source="both",
    )
    assert response["success"] is False
    assert response["content"] == "这次查询没能完成，请稍后再试。"
    assert response["error"] == "这次查询没能完成，请稍后再试。"
    assert response["route"] == "sql+rag"


def test_build_chat_response_uses_search_empty_and_llm_error_fallbacks():
    empty = _build(assistant_content="", result=None, no_search_result=True)
    assert empty["success"] is True
    assert empty["content"] == "错误: 未知错误"
    assert empty["route"] == "search-empty"
    failed = _build(assistant_content="", result={"success": False, "error": "offline"})
    assert failed["success"] is False
    assert failed["content"] == "错误: offline"
    assert failed["error"] == "offline"

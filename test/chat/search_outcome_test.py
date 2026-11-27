from models.chat.content import RAG_NO_ANSWER_TOKEN, is_rag_no_answer
from models.chat.search_outcome import finalize_search_answer


def test_rag_refusal_detection_preserves_supported_statements():
    for refusal in (
        '### 知识说明\n**抱歉**，现有资料中没有全省人数的数据，无法回答该问题。',
        '根据现有资料，没有全省人数的数据，所以无法回答该问题。',
        '根据已有资料，未检索到相关内容。',
        '根据现有资料，无法确认全省员工总人数。',
        '当前知识库没有可用信息。',
        f'### 回答\n`{RAG_NO_ANSWER_TOKEN}`',
    ):
        assert is_rag_no_answer(refusal), refusal
    for answer in (
        '无法提供纸质证明的申请人可以提交电子证明。',
        '未找到设备泄漏信息。',
        '登记在册的员工共 0 人。',
        '根据现有资料，无法确认是否有专属要求。通用标准需要通过验收。',
    ):
        assert not is_rag_no_answer(answer), answer


def test_rag_no_answer_keeps_verified_sql_fact_and_discards_references():
    stats = {"status": "ok"}
    result = finalize_search_answer(
        assistant_content="知识库未命中", result={"success": True},
        injected_content="证据", hits=[{"id": "irrelevant"}], rag_stats=stats,
        sql_answer="已验证事实", combine_sql_and_rag=True, no_search_result=False,
        is_rag_no_answer=lambda _content: True,
        empty_message="没有结果", combine_answers=lambda *_: "合并答案",
    )
    assert result == {
        "assistant_content": "已验证事实",
        "hits": [],
        "combine_sql_and_rag": False,
        "no_search_result": False,
        "search_error": False,
    }
    assert stats["llm_answerable"] is False


def test_rag_no_answer_without_sql_uses_empty_result_message():
    result = finalize_search_answer(
        assistant_content="知识库未命中", result={"success": True},
        injected_content="证据", hits=[{"id": "irrelevant"}], rag_stats={},
        sql_answer=None, combine_sql_and_rag=False, no_search_result=False,
        is_rag_no_answer=lambda _content: True,
        empty_message="没有结果", combine_answers=lambda *_: "合并答案",
    )
    assert result["assistant_content"] == "没有结果"
    assert result["hits"] == []
    assert result["no_search_result"] is True


def test_search_outcome_only_combines_when_no_rag_no_answer_was_detected():
    calls = []
    result = finalize_search_answer(
        assistant_content="知识说明", result={"success": True},
        injected_content="证据", hits=[{"id": "relevant"}], rag_stats={},
        sql_answer="事实", combine_sql_and_rag=True, no_search_result=False,
        is_rag_no_answer=lambda _content: False,
        empty_message="没有结果", combine_answers=lambda sql, rag: calls.append((sql, rag)) or "组合",
    )
    assert calls == [("事实", "知识说明")]
    assert result["assistant_content"] == "组合"
    assert result["hits"] == [{"id": "relevant"}]
    assert result["combine_sql_and_rag"] is True


def test_search_outcome_preserves_existing_empty_result_state():
    result = finalize_search_answer(
        assistant_content="没有结果", result=None, injected_content=None,
        hits=[], rag_stats={}, sql_answer=None, combine_sql_and_rag=False,
        no_search_result=True, is_rag_no_answer=lambda _content: False,
        empty_message="没有结果", combine_answers=lambda *_: "组合",
    )
    assert result["no_search_result"] is True

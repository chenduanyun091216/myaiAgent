from models.chat.search_preparation import prepare_search_generation_context


def test_search_context_uses_only_current_injected_evidence_and_disables_cache():
    history = [{"role": "user", "content": "历史问题"}]
    calls = []

    def add_attachment_policy(messages):
        calls.append(messages)
        return [*messages, {"role": "system", "content": "附件规则"}]

    context = prepare_search_generation_context(
        sql_answer="SQL事实",
        hits=[{"document": "当前检索证据"}],
        has_attachment_context=True,
        no_search_result=False,
        search_error=False,
        model_history=history,
        injected_content="当前问题与证据",
        rag_system_prompt="RAG规则",
        empty_message="没有结果",
        unavailable_message="服务不可用",
        add_attachment_policy=add_attachment_policy,
        requested_use_cache=True,
    )

    assert context == {
        "assistant_content": "",
        "no_search_result": False,
        "llm_history": [
            {"role": "system", "content": "RAG规则"},
            {"role": "user", "content": "当前问题与证据"},
            {"role": "system", "content": "附件规则"},
        ],
        "use_cache": False,
    }
    assert calls == [[
        {"role": "system", "content": "RAG规则"},
        {"role": "user", "content": "当前问题与证据"},
    ]]
    assert history == [{"role": "user", "content": "历史问题"}]


def test_search_context_allows_attachment_turn_to_continue_after_empty_search():
    context = prepare_search_generation_context(
        sql_answer=None,
        hits=[],
        has_attachment_context=True,
        no_search_result=True,
        search_error=False,
        model_history=[{"role": "user", "content": "总结附件"}],
        injected_content=None,
        rag_system_prompt="RAG规则",
        empty_message="没有结果",
        unavailable_message="服务不可用",
        add_attachment_policy=lambda messages: [*messages, {"role": "system", "content": "附件规则"}],
        requested_use_cache=False,
    )

    assert context["assistant_content"] == ""
    assert context["no_search_result"] is False
    assert context["llm_history"] == [
        {"role": "user", "content": "总结附件"},
        {"role": "system", "content": "附件规则"},
    ]


def test_search_context_preserves_empty_and_error_responses():
    base = {
        "sql_answer": None,
        "hits": [],
        "has_attachment_context": False,
        "model_history": [],
        "injected_content": None,
        "rag_system_prompt": "RAG规则",
        "empty_message": "没有查询到结果",
        "unavailable_message": "查询服务暂时不可用，请稍后重试。",
        "add_attachment_policy": lambda messages: messages,
        "requested_use_cache": True,
    }

    empty = prepare_search_generation_context(
        **base, no_search_result=True, search_error=False,
    )
    failed = prepare_search_generation_context(
        **base, no_search_result=False, search_error=True,
    )

    assert empty["assistant_content"] == "没有查询到结果"
    assert empty["no_search_result"] is True
    assert empty["use_cache"] is True
    assert failed["assistant_content"] == "查询服务暂时不可用，请稍后重试。"
    assert failed["no_search_result"] is False

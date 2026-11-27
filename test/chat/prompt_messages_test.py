from models.chat.prompt_messages import build_template_messages


def test_template_messages_with_retrieval_context_drop_old_system_messages():
    history = [
        {"role": "system", "content": "旧系统"},
        {"role": "user", "content": "旧问题"},
        {"role": "user", "content": "当前检索证据"},
    ]
    calls = []

    def attachment_policy(messages):
        calls.append(messages)
        return [*messages, {"role": "system", "content": "附件策略"}]

    messages = build_template_messages(
        "模板提示", history, injected_content="当前检索证据",
        rag_system_prompt="RAG 规则", has_attachment_context=True,
        add_attachment_policy=attachment_policy,
    )
    assert messages == [
        {"role": "system", "content": "模板提示\n\nRAG 规则"},
        {"role": "user", "content": "旧问题"},
        {"role": "user", "content": "当前检索证据"},
        {"role": "system", "content": "附件策略"},
    ]
    assert calls == [messages[:-1]]


def test_template_messages_without_retrieval_context_preserve_full_history():
    history = [{"role": "system", "content": "原系统"}, {"role": "user", "content": "问题"}]
    messages = build_template_messages(
        "模板提示", history, injected_content=None,
        rag_system_prompt="RAG 规则", has_attachment_context=False,
        add_attachment_policy=lambda value: value,
    )
    assert messages == [{"role": "system", "content": "模板提示"}, *history]

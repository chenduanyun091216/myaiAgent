"""会话模板提示词消息构造。"""


def build_template_messages(
    template_prompt, llm_history, *, injected_content, rag_system_prompt,
    has_attachment_context, add_attachment_policy,
):
    """按检索/普通对话语义将模板提示词与会话消息组合。"""
    if injected_content is not None:
        messages = [
            {"role": "system", "content": template_prompt + "\n\n" + rag_system_prompt},
            *[message for message in llm_history if message.get("role") != "system"],
        ]
    else:
        messages = [{"role": "system", "content": template_prompt}, *llm_history]
    if has_attachment_context:
        messages = add_attachment_policy(messages)
    return messages

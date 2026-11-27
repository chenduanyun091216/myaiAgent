"""Prepare SQL/RAG evidence and conversation context for answer generation."""


def prepare_search_generation_context(
    *,
    sql_answer,
    hits,
    has_attachment_context,
    no_search_result,
    search_error,
    model_history,
    injected_content,
    rag_system_prompt,
    empty_message,
    unavailable_message,
    add_attachment_policy,
    requested_use_cache,
):
    """Apply search fallbacks and build the model-only history for this turn."""
    assistant_content = sql_answer if sql_answer and not hits else ""
    if no_search_result and has_attachment_context:
        no_search_result = False
    if no_search_result:
        assistant_content = empty_message
    elif search_error:
        assistant_content = unavailable_message

    llm_history = model_history
    if injected_content is not None:
        llm_history = [
            {"role": "system", "content": rag_system_prompt},
            {"role": "user", "content": injected_content},
        ]
        native_blocks = model_history[-1].get('_native_attachment_blocks') if model_history else None
        if native_blocks:
            llm_history[-1]['_native_attachment_blocks'] = native_blocks
    if has_attachment_context:
        llm_history = add_attachment_policy(llm_history)

    return {
        "assistant_content": assistant_content,
        "no_search_result": no_search_result,
        "llm_history": llm_history,
        "use_cache": False if injected_content is not None else requested_use_cache,
    }

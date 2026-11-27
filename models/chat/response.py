"""会话聊天响应组装。"""


def build_result_presentation(content, result_tables):
    """Keep the canonical answer for history while streaming only prose beside the tables."""
    if not content or not result_tables:
        return {}
    paragraphs = content.split('\n\n')
    introductions = {table.get('_heading') for table in result_tables}
    first = paragraphs[0]
    overview = ''
    if first and first not in introductions and not first.startswith(('#', '|', '**结论**')):
        overview = paragraphs.pop(0)
    for table in result_tables:
        try:
            index = paragraphs.index(table['_markdown'])
        except ValueError:
            return {}
        paragraphs.pop(index)
        notice = f"以上为前 {len(table['rows'])} 行。"
        if table['truncated'] and paragraphs[index:index + 1] == [notice]:
            paragraphs.pop(index)
        if len(result_tables) == 1 and table.get('_heading') in paragraphs[:index]:
            paragraphs.remove(table['_heading'])
    return {
        'result_tables': [{key: table[key] for key in ('title', 'columns', 'rows', 'truncated')}
                          for table in result_tables],
        'result_overview': overview,
        'display_content': '\n\n'.join(paragraphs),
    }


def build_chat_response_data(
    *, assistant_content, result, session_id, message_count, search_error,
    sql_answer, no_search_result, search_evidence_source, injected_content,
    rag_references, attachments, sql_stats, rag_stats, query_rewrite_stats,
    generation_stats, total_ms,
):
    """构造非流式会话响应，保持既有 API 字段和路由标签语义。"""
    result = result or {}
    if search_evidence_source == "both":
        route_label = "sql+rag"
    elif search_evidence_source == "rag":
        route_label = "rag"
    elif sql_answer:
        route_label = "sql"
    elif no_search_result:
        route_label = "search-empty"
    elif search_error:
        route_label = "search-error"
    elif injected_content is not None:
        route_label = "rag"
    else:
        route_label = "llm"

    llm_ok = not search_error and (
        bool(sql_answer) or no_search_result or result.get("success", False)
    )
    return {
        "success": llm_ok,
        "content": assistant_content or f"错误: {result.get('error', '未知错误')}",
        "error": assistant_content if search_error else result.get("error"),
        "token_usage": (result.get("data") or {}).get("usage"),
        "from_cache": result.get("from_cache", False),
        "session_id": session_id,
        "message_count": message_count,
        "route": route_label,
        "rag_references": rag_references,
        "attachments": attachments,
        "stats": {
            "query_rewrite": query_rewrite_stats,
            "sql": sql_stats,
            "rag": rag_stats,
            "generation": generation_stats,
            "total_ms": total_ms,
        },
    }

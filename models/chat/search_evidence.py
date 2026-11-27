"""Small helpers for choosing verified SQL and retrieval evidence."""

import logging

logger = logging.getLogger(__name__)

_SEARCH_EVIDENCE_PROMPT = (
    "请判断下面的问题最终应使用哪些检索证据回答。只输出一个小写单词：sql、rag 或 both。\n"
    "sql：数据库结果已经完整回答问题；rag：知识文档已经完整回答问题；"
    "both：需要数据库事实和知识说明共同回答。不要输出其他内容。\n\n"
    "用户问题：{question}\n\n"
    "数据库结果：{sql_answer}\n\n"
    "知识检索结果：\n{rag_lines}"
)


def requires_verified_sql_query(history, rewrite_result, history_rounds):
    """Require another SQL attempt when a contextual follow-up uses recent SQL facts."""
    if rewrite_result.get("requires_context") is not True:
        return False
    recent = history[-(max(1, int(history_rounds)) * 2 + 1):]
    return any(
        message.get("role") == "assistant"
        and isinstance(message.get("sql_stats"), dict)
        and message["sql_stats"].get("has_data") is True
        for message in recent
    )


async def choose_search_evidence(client, question, sql_answer, hits, build_rag_lines):
    """Select SQL, RAG, or both; conservatively retain both if selection fails."""
    rag_lines = build_rag_lines(hits)
    from models.chat.query_prompts import aget_query_retrieval_prompt

    prompt = (await aget_query_retrieval_prompt("evidence_selector")).format(
        question=question,
        sql_answer=sql_answer,
        rag_lines="\n".join(rag_lines),
    )
    try:
        messages = [{"role": "user", "content": prompt}]
        from models.chat.query_prompts import alog_query_retrieval_prompt

        await alog_query_retrieval_prompt("evidence_selector", messages)
        result = await client.achat(
            messages=messages,
            stream=False,
            use_cache=False,
        )
        choice = str(
            (((result or {}).get("data") or {}).get("choices") or [{}])[0]
            .get("message", {}).get("content", "")
        ).strip().lower()
        if choice in {"sql", "rag", "both"}:
            return choice
    except Exception:
        logger.warning("search evidence selection failed; use both sources", exc_info=True)
    return "both"

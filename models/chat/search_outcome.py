"""SQL/RAG 生成结果的统一收敛规则。"""

import logging

from models.chat.content import RAG_NO_ANSWER_TOKEN

logger = logging.getLogger(__name__)

SEARCH_UNAVAILABLE_MESSAGE = "这次查询没能完成，请稍后再试。"
GENERAL_ANSWER_UNAVAILABLE_MESSAGE = "暂时无法生成通用回答，请稍后再试。"


async def generate_general_answer(client, question, *, options, namecode):
    """用原始问题生成独立的通用回答，避免把检索候选当作依据。"""
    result = await client.achat(
        messages=[
            {"role": "system", "content": (
                "请用通用知识直接回答用户的问题。涉及具体单位、个人、内部制度、业务数据"
                "或其他无法核实的事实时，说明无法确认，并在适合时给出通用方法。"
                "不要编造数据或引用。只输出正文。"
            )},
            {"role": "user", "content": question},
        ],
        use_cache=False,
        temperature=options.get("temperature"),
        top_p=options.get("top_p"),
        presence_penalty=options.get("presence_penalty", 1),
        namecode=namecode,
    )
    if result.get("success"):
        choices = (result.get("data") or {}).get("choices") or []
        answer = (choices[0].get("message", {}).get("content") or "").strip() if choices else ""
        if answer and RAG_NO_ANSWER_TOKEN not in answer:
            return f"本次未能从数据库和知识库获取可用答案，以下是通用回答。\n\n{answer}"
    logger.warning("查询检索未命中后的通用回答生成失败")
    return ""


def finalize_search_answer(
    *, assistant_content, result, injected_content, hits, rag_stats,
    sql_answer, combine_sql_and_rag, no_search_result, is_rag_no_answer, empty_message,
    combine_answers, sql_failed=False,
):
    """应用 RAG 未命中或生成失败时的回退规则，保留可用的 SQL 事实。"""
    generated = bool((result or {}).get("success"))
    rag_no_answer = injected_content is not None and generated and is_rag_no_answer(assistant_content)
    search_error = False
    if injected_content is not None and (rag_no_answer or not generated):
        hits = []
        combine_sql_and_rag = False
        if rag_no_answer:
            rag_stats["llm_answerable"] = False
        elif not generated:
            rag_stats["generation_status"] = "failed"
        if sql_answer:
            assistant_content = sql_answer
        elif sql_failed or rag_stats.get("status") == "failed":
            assistant_content = SEARCH_UNAVAILABLE_MESSAGE
            search_error = True
        else:
            assistant_content = empty_message
            no_search_result = True
    elif combine_sql_and_rag:
        assistant_content = combine_answers(sql_answer, assistant_content)
    return {
        "assistant_content": assistant_content,
        "hits": hits,
        "combine_sql_and_rag": combine_sql_and_rag,
        "no_search_result": no_search_result,
        "search_error": search_error,
    }

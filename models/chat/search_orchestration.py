"""SQL and retrieval branch orchestration for session search."""

import asyncio
import logging
import re
import time

from models.rag.budget import RetrievalBudget, await_retrieval

logger = logging.getLogger(__name__)


def _independent_document_question(content, classify_intent):
    clauses = [part.strip() for part in re.split(r'[。！？!?；;\n]+|(?=另外|另请|另问)', content) if part.strip()]
    if len(clauses) < 2:
        return ''
    return '。'.join(part for part in clauses if classify_intent(part) == 'knowledge' and not re.search(
        r'其中|上述|前述|前面|上面|以上|刚才|上轮|这些|这[类批项个组]|该[范围类批项组对象]|同一|相同', part,
    ))


def _previous_source_references(history):
    if len(history) < 2 or [turn.get('role') for turn in history[-2:]] != ['user', 'assistant']:
        return []
    return [ref for ref in history[-1].get('rag_references') or [] if isinstance(ref, dict)
            and isinstance(ref.get('id'), str) and ref['id']
            and isinstance(ref.get('collection'), str) and ref['collection']][:3]


async def execute_search_branches(
    request,
    *,
    content,
    rag_base_content,
    history,
    previous_history,
    client,
    namecode,
    config,
    default_collection,
    sql_mode,
    rewrite_history_rounds,
    rewrite_enabled,
    rewrite_conversation_query,
    classify_search_intent,
    build_sql_question,
    retrieve_documents,
    build_rag_content,
    require_sql_query,
    choose_search_evidence,
    run_in_threadpool,
    await_with_disconnect,
    business_sql=None,
    sql_slots=None,
    rag_threadpool=None,
    database_search=True,
    query_retrieval_prompts=None,
    attachment_context='',
):
    """Run enabled search branches and return their selected answer evidence."""
    progress_callback = getattr(
        getattr(request, "state", None), "chat_progress_callback", None,
    )

    def report_progress(text, status="completed", event_id=None):
        if callable(progress_callback):
            event = {"text": text, "status": status}
            if event_id:
                event["id"] = event_id
            progress_callback(event)

    rag_budget = RetrievalBudget()
    rewrite_started = time.perf_counter()
    report_progress("正在分析问题与对话上下文", "running", "search-context")
    pending_question = None
    if business_sql and len(previous_history) >= 2:
        user_turn, assistant = previous_history[-2:]
        stats = assistant.get('sql_stats') or {}
        if user_turn['role'] == 'user' and assistant['role'] == 'assistant' and stats.get('topic_status') == 'clarify':
            pending_question = ('上一轮问题：' + user_turn['content'] + '\n待澄清：' + stats['topic_prompt']
                                + '\n用户最新回复：' + content)
    if pending_question:
        rewrite_result = {"standalone_query": pending_question, "requires_context": True,
                          "confidence": 1.0, "status": "topic_clarification"}
    elif previous_history and rewrite_enabled:
        async def rewrite():
            async with asyncio.timeout(rag_budget.remaining()):
                return await rewrite_conversation_query(
                    content, history, client, namecode=namecode,
                    history_rounds=rewrite_history_rounds,
                )
        try:
            rewrite_result = await await_with_disconnect(request, rewrite())
        except TimeoutError:
            rewrite_result = {
                "standalone_query": content, "requires_context": False,
                "confidence": 0.0, "status": "timeout",
            }
    else:
        rewrite_result = {
            "standalone_query": content,
            "requires_context": False,
            "confidence": 1.0,
            "status": "disabled" if not rewrite_enabled else "no_history",
        }

    retrieval_question = rewrite_result["standalone_query"]
    report_progress("问题与对话上下文分析完成", "completed", "search-context")
    report_progress("正在识别查询意图", "running", "search-intent")
    query_intent = classify_search_intent(f"{content}\n{retrieval_question}")
    report_progress("查询意图识别完成", "completed", "search-intent")
    sql_question = build_sql_question(content, retrieval_question, query_intent)
    if pending_question:
        sql_question = pending_question
    must_query_sql = bool(pending_question) or require_sql_query(history, rewrite_result, rewrite_history_rounds)
    rewrite_stats = {
        "status": rewrite_result["status"],
        "context_used": retrieval_question != content,
        "requires_sql_query": must_query_sql,
        "confidence": rewrite_result["confidence"],
        "total_ms": round((time.perf_counter() - rewrite_started) * 1000),
        "intent": query_intent,
    }
    sql_selected = database_search and business_sql is not None
    rag_selected = bool(config.get('rag_enabled', True))
    rewrite_stats.update(sql_selected=sql_selected, rag_selected=rag_selected)
    logger.info("rag stage=query_rewrite trace_id=%s status=%s rewritten=%s intent=%s "
                "rag_selected=%s sql_selected=%s elapsed_ms=%s",
                rag_budget.trace_id, rewrite_stats["status"], rewrite_stats["context_used"], query_intent,
                rag_selected, sql_selected, rewrite_stats["total_ms"])

    sql_stats = {"status": "skipped"}
    rag_stats = {"status": "skipped"}
    result_tables = []
    sql_task = None
    rag_task = None
    if sql_selected:
        report_progress("正在查询业务数据库", "running", "sql-branch")

        async def run_business():
            from contextlib import nullcontext

            try:
                async with sql_slots if sql_slots is not None else nullcontext():
                    result = await business_sql(sql_question, sql_stats, result_tables=result_tables)
            except Exception:
                report_progress("数据库查询失败", "failed", "sql-branch")
                raise
            report_progress("数据库查询完成", "completed", "sql-branch")
            return result

        sql_task = run_business()

    if rag_selected:
        prior_references = _previous_source_references(previous_history) if sql_mode == 'agent_nl2sql' else []
        rag_stats["trace_id"] = rag_budget.trace_id

        def run_rag_branch(metrics, question):
            return retrieve_documents(
                content,
                config.get("rag_collection", [default_collection]),
                config.get("rag_top_k", 20),
                metrics,
                config.get("rerank_enabled", True),
                config.get("rag_llm_top_n", 8),
                [question] if question != content else None,
                question,
                **({"prior_references": prior_references} if prior_references else {}),
            )

        async def run_bounded_rag(budget, question):
            report_progress("正在检索知识库", "running", "rag-branch")
            metrics = dict(rag_stats)
            try:
                result = await await_retrieval(
                    budget, rag_threadpool or run_in_threadpool, lambda: run_rag_branch(metrics, question),
                )
            except TimeoutError:
                rag_stats.update(status="failed", scope_status="timeout", hits=0)
                report_progress("知识库检索超时", "failed", "rag-branch")
                return []
            except Exception:
                report_progress("知识库检索失败", "failed", "rag-branch")
                raise
            rag_stats.update(metrics)
            report_progress(f"知识库检索完成 · {len(result or [])} 条候选", "completed", "rag-branch")
            return result

        rag_task = run_bounded_rag

    sql_answer = None
    independent_knowledge = query_intent == 'knowledge' and not must_query_sql and sql_mode == 'agent_nl2sql'
    document_question = (_independent_document_question(content, classify_search_intent)
                         if query_intent == 'hybrid' and sql_mode == 'agent_nl2sql' else '')
    hits = []
    if sql_task is not None or rag_task is not None:
        tasks = [task for task in (sql_task, rag_task(rag_budget, retrieval_question) if rag_task else None)
                 if task is not None]
        results = await await_with_disconnect(request, asyncio.gather(*tasks, return_exceptions=True))
        index = 0
        if sql_task is not None:
            result = results[index]
            index += 1
            if isinstance(result, BaseException):
                error_for_log = type(result).__name__ if sql_mode == "agent_nl2sql" else result
                logger.warning("sql branch fail in search mode: %r", error_for_log)
                sql_stats["status"] = "failed"
            else:
                sql_answer = result
        if rag_task is not None:
            result = results[index]
            if isinstance(result, BaseException):
                logger.warning("rag branch fail in search mode: %r", result)
                rag_stats["status"] = "failed"
            else:
                hits = result or []

    search_evidence_source = None
    injected_content = None
    combine_sql_and_rag = False
    no_search_result = False
    search_error = False
    evidence_selection_started = False
    prepared_answer = None
    clarification = None
    if (independent_knowledge or document_question) and hits and sql_stats.get('topic_status') == 'clarify':
        clarification, sql_answer = sql_answer, None
    elif sql_stats.get('topic_status') == 'clarify':
        hits = []
    elif sql_stats.get('topic_status') == 'unavailable' or (sql_stats.get('has_data') is False and not sql_stats.get('verified_empty')):
        sql_answer = None
    if sql_mode == 'agent_nl2sql' and hits and not config.get('_native_attachments'):
        from models.chat.knowledge_composition import combine_knowledge
        from models.llm.usage import llm_usage_context
        report_progress('正在结合查询结果与相关资料整理回答', 'running', 'nl2sql-compose')
        excerpts = {}
        with llm_usage_context(namecode):
            prepared_answer, used = await await_with_disconnect(request, combine_knowledge(
                client,
                (document_question if clarification else '') or retrieval_question,
                sql_answer or '', hits, excerpts=excerpts, stats=rag_stats,
                privacy_enabled=bool(config.get('privacy_enabled', False)), attachment_context=attachment_context,
                namecode=namecode, prompt=(query_retrieval_prompts or {}).get('nl2sql_knowledge'),
            ))
        references = []
        for index in used:
            hit = dict(hits[index])
            if index in excerpts:
                hit['document'] = excerpts[index]
                hit.pop('rerank_window', None)
            references.append(hit)
        hits = references
        logger.info('rag stage=composition trace_id=%s status=%s candidates=%d clipped=%d passages=%d attempts=%d ms=%d',
                    rag_budget.trace_id, rag_stats.get('composition_status', 'unknown'),
                    rag_stats.get('composition_candidates', 0), rag_stats.get('composition_clipped', 0),
                    rag_stats.get('evidence_passages', 0), rag_stats.get('composition_attempts', 0),
                    rag_stats.get('composition_ms', 0))
        if hits:
            if clarification and document_question:
                prepared_answer += '\n\n' + clarification
                sql_stats['topic_prompt'] = clarification
                sql_answer = clarification
            elif clarification:
                sql_stats.pop('topic_status', None)
                sql_stats.pop('query_scope', None)
            search_evidence_source = 'both' if sql_answer and not clarification else 'rag'
            if not sql_answer and sql_stats.get('status') == 'failed':
                prepared_answer = '数据库查询未完成，本轮仅取得资料依据。\n\n' + prepared_answer
        else:
            sql_answer = sql_answer or clarification
            search_evidence_source = 'sql' if sql_answer else None
        report_progress('查询结果与相关资料整理完成', 'completed', 'nl2sql-compose')
    elif sql_answer and hits:
        if query_intent == "hybrid" or must_query_sql:
            source = "both"
        elif query_intent == "structured":
            source = "sql"
        elif query_intent == "knowledge":
            source = "rag"
        else:
            evidence_selection_started = True
            report_progress("正在选择相关检索证据", "running", "search-evidence")
            source = await choose_search_evidence(client, content, sql_answer, hits)
        search_evidence_source = source
        rewrite_stats["evidence_source"] = source
        source_text = {"sql": "业务数据库", "rag": "知识库", "both": "业务数据库与知识库"}.get(source)
        if source_text:
            report_progress(
                f"已选定{source_text}作为回答依据",
                "completed",
                "search-evidence" if evidence_selection_started else None,
            )
        if source == "sql":
            hits = []
        else:
            combine_sql_and_rag = source != "rag"
            injected_content = build_rag_content(rag_base_content, hits, standalone_query=retrieval_question)
    elif hits:
        report_progress("已选定知识库内容作为回答依据")
        injected_content = build_rag_content(rag_base_content, hits, standalone_query=retrieval_question)
    if hits and not (prepared_answer or injected_content):
        hits = []
        combine_sql_and_rag = False
        search_evidence_source = None
    if not sql_answer and not hits:
        if (sql_stats.get("status") == "failed" or rag_stats.get("status") == "failed"
                or rag_stats.get('composition_status') == 'failed'):
            search_error = True
        else:
            no_search_result = True

    if injected_content and rag_stats.get("comparison_evidence"):
        coverage = rag_stats["comparison_evidence"]
        hints = [
            f"比较对象 {index}：参考片段 " + "、".join(map(str, references))
            if references else f"比较对象 {index}：当前证据未确认"
            for index, references in enumerate(coverage, 1)
        ]
        injected_content += ("\n\n【比较证据覆盖】按问题中对象的出现顺序。"
                             "只比较已获证据支持的内容，证据缺失的一方明确说明无法确认。\n"
                             + "\n".join(hints))

    if sql_answer and not hits and not search_evidence_source:
        report_progress("已选定数据库查询结果作为回答依据")

    logger.info("rag stage=search_result trace_id=%s status=%s evidence=%s hits=%d",
                rag_budget.trace_id, rag_stats.get("scope_status", rag_stats["status"]),
                search_evidence_source or ("rag" if hits else "sql" if sql_answer else "none"), len(hits))
    return {
        "sql_answer": sql_answer,
        "result_tables": result_tables if sql_answer else [],
        "prepared_answer": prepared_answer,
        "hits": hits,
        "injected_content": injected_content,
        "combine_sql_and_rag": combine_sql_and_rag,
        "search_evidence_source": search_evidence_source,
        "no_search_result": no_search_result,
        "search_error": search_error,
        "sql_stats": sql_stats,
        "rag_stats": rag_stats,
        "query_rewrite_stats": rewrite_stats,
    }

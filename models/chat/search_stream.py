"""Stream and persist the answer for a prepared SQL/RAG search turn."""

import asyncio
import time

from models.chat import router as chat_router
from models.chat.generation import prepare_chat_generation_input
from models.chat.response import build_result_presentation
from models.chat.search_outcome import (
    GENERAL_ANSWER_UNAVAILABLE_MESSAGE,
    finalize_search_answer,
    generate_general_answer,
)
from models.chat.sse import encode_json_event


async def build_search_stream_context(
    *,
    assistant_content,
    session_service,
    session_id,
    hits,
    sql_stats,
    rag_stats,
    combine_sql_and_rag,
    attachments,
    template_id,
    llm_history,
    injected_content,
    rag_system_prompt,
    has_attachment_context,
    template_options,
    requested_temperature,
    requested_top_p,
    presence_penalty,
    sql_answer,
    load_template,
    add_attachment_policy,
    build_rag_references,
    run_in_threadpool,
    result_tables=None,
    no_search_result=False,
):
    """Build the internal search context consumed by the SSE response path."""
    if assistant_content:
        return {
            "_stream_context": True,
            "content": assistant_content,
            "sql_answer": sql_answer,
            "session_id": session_id,
            "message_count": await run_in_threadpool(session_service.message_count, session_id),
            "rag_references": build_rag_references(hits),
            "_reference_hits": _reference_hits(hits),
            "sql_stats": sql_stats,
            "rag_stats": rag_stats,
            "combine_sql_and_rag": combine_sql_and_rag,
            "attachments": attachments,
            **({'no_search_result': True} if no_search_result else {}),
            **({'result_tables': result_tables} if result_tables else {}),
        }

    messages, temperature, top_p = await prepare_chat_generation_input(
        template_id=template_id,
        llm_history=llm_history,
        injected_content=injected_content,
        rag_system_prompt=rag_system_prompt,
        has_attachment_context=has_attachment_context,
        template_options=template_options,
        requested_temperature=requested_temperature,
        requested_top_p=requested_top_p,
        load_template=load_template,
        add_attachment_policy=add_attachment_policy,
    )
    return {
        "_stream_context": True,
        "messages": messages,
        "temperature": temperature,
        "top_p": top_p,
        "presence_penalty": presence_penalty,
        "session_id": session_id,
        "rag_references": build_rag_references(hits),
        "_reference_hits": _reference_hits(hits),
        "sql_answer": sql_answer,
        "combine_sql_and_rag": combine_sql_and_rag,
        "sql_stats": sql_stats,
        "rag_stats": rag_stats,
        "attachments": attachments,
    }


def _reference_hits(hits):
    return [{key: hit.get(key) for key in ("id", "collection", "metadata")}
            for hit in (hits or []) if str(hit.get("document") or "").strip()]


def _visible_reference_keys(username, hits, app_collections=None):
    from models.rag.scope import (
        PUBLIC_COLLECTIONS, is_published_knowledge_chunk, published_knowledge_ids, resolve_owner_scope,
    )
    from models.rag.vector_sources import ready_vector_sources, vector_chunk_visible
    from models.storage.database import get_database

    hit_collections = {hit["collection"] for hit in hits}
    collections = (resolve_owner_scope(username, [hit["collection"] for hit in hits], include_public=True).collections
                   if app_collections is None else hit_collections.intersection(app_collections))
    public = PUBLIC_COLLECTIONS.intersection(collections)
    private = set(collections) - public
    published = published_knowledge_ids(get_database(), public) if public else {}
    ready = ready_vector_sources(get_database(), private) if private else {}
    result = set()
    for hit in hits:
        name, chunk_id, metadata = hit["collection"], hit["id"], hit["metadata"]
        if name in public and is_published_knowledge_chunk(chunk_id, metadata, published[name]):
            result.add((name, str(chunk_id or "")))
        if name in private and vector_chunk_visible(metadata, ready[name]):
            result.add((name, str(chunk_id or "")))
    return result


async def reference_hits_visible(username, hits, run_in_threadpool, *, app_collections=None):
    references = _reference_hits(hits)
    try:
        args = () if app_collections is None else (app_collections,)
        keys = await run_in_threadpool(_visible_reference_keys, username, references, *args)
    except Exception:
        return False
    return all((item['collection'], str(item['id'] or '')) in keys for item in references)


async def stream_search_answer(
    request,
    payload,
    *,
    session_service,
    session_id,
    namecode,
    data,
    attachments,
    default_name_code,
    started_at,
    get_client,
    run_in_threadpool,
    clock=time.perf_counter,
    rag_username=None,
    app_collections=None,
):
    """Yield search-mode SSE frames while preserving answer and persistence rules."""
    answer = payload.get('content') or ''
    rag_references = payload.get('rag_references') or []
    reference_hits = payload.get('_reference_hits') or []
    messages = payload.get('messages')
    sql_answer = payload.get('sql_answer')
    rag_stats = payload.get('rag_stats')
    no_search_result = payload.get('no_search_result', False)
    client = None

    async def visible_references(references):
        if not references or not reference_hits:
            return references
        try:
            args = () if app_collections is None else (app_collections,)
            keys = await run_in_threadpool(_visible_reference_keys, rag_username, reference_hits, *args)
        except Exception:
            return []
        return [reference for reference in references
                if (reference.get('collection'), reference.get('id')) in keys]

    checked = await visible_references(rag_references)
    if len(checked) != len(rag_references):
        # The prepared prompt includes withdrawn evidence and cannot be sent.
        answer = sql_answer or ''
        checked = []
        messages = None
    rag_references = checked
    token_usage = None
    presentation = {}
    answer_sent = False
    if not answer and messages:
        client = get_client()
        from models.chat.query_prompts import alog_query_retrieval_prompt

        await alog_query_retrieval_prompt("rag_answer", payload['messages'])
        answer_parts = []
        visible_answer_parts = []
        pending_answer = ''
        response_started = False
        generated = True
        no_answer_token = chat_router.RAG_NO_ANSWER_TOKEN
        async for chunk in client.astream(
            payload['messages'],
            presence_penalty=payload.get('presence_penalty', 1),
            temperature=payload.get('temperature'),
            top_p=payload.get('top_p'),
            namecode=namecode,
        ):
            if await request.is_disconnected():
                return
            if chunk.get('type') == 'text':
                chunk_content = str(chunk.get('content') or '')
                if not chunk_content:
                    continue
                answer_parts.append(chunk_content)
                # 有 SQL 事实可回退时，先校验完整知识成稿，再决定是否展示。
                if sql_answer:
                    continue
                if response_started:
                    visible_content = chunk_content
                else:
                    pending_answer += chunk_content
                    pending_normalized = pending_answer.lstrip(' \t\n`*')
                    if (
                        no_answer_token.startswith(pending_normalized)
                        or pending_normalized.startswith(no_answer_token)
                    ):
                        continue
                    if chat_router.is_rag_no_answer(pending_answer):
                        continue
                    response_started = True
                    visible_content = pending_answer
                    pending_answer = ''
                visible_answer_parts.append(visible_content)
                answer_sent = True
                yield encode_json_event('delta', {'content': visible_content})
            elif chunk.get('type') == 'usage':
                token_usage = chunk.get('usage') or token_usage
                yield encode_json_event('usage', token_usage)
            elif chunk.get('type') == 'error':
                generated = False
                break
        outcome = finalize_search_answer(
            assistant_content=''.join(answer_parts), result={'success': generated},
            injected_content=messages, hits=rag_references, rag_stats=rag_stats if rag_stats is not None else {},
            sql_answer=sql_answer, combine_sql_and_rag=payload.get('combine_sql_and_rag', False),
            no_search_result=False, is_rag_no_answer=chat_router.is_rag_no_answer,
            empty_message=chat_router.SEARCH_EMPTY_MESSAGE,
            combine_answers=chat_router.combine_sql_and_rag_answer,
            sql_failed=(payload.get('sql_stats') or {}).get('status') == 'failed',
        )
        answer, rag_references = outcome['assistant_content'], outcome['hits']
        no_search_result = outcome['no_search_result'] or outcome['search_error']
        checked = await visible_references(rag_references)
        if len(checked) != len(rag_references):
            answer = sql_answer or ''
            checked = []
        rag_references = checked
        if answer and not no_search_result:
            visible_answer = ''.join(visible_answer_parts)
            if not visible_answer:
                answer_sent = True
                yield encode_json_event('delta', {'content': answer})
            elif visible_answer != answer:
                yield encode_json_event('replace', {'content': answer, 'rag_references': rag_references})
    if answer and not messages and not no_search_result:
        presentation = build_result_presentation(answer, payload.get('result_tables'))
        text = presentation.get('display_content', answer)
        if presentation:
            if await request.is_disconnected():
                return
            yield encode_json_event('result_tables', {
                'tables': presentation['result_tables'], 'overview': presentation['result_overview'],
            })
        chunk_size = max(24, (len(text) + 59) // 60)
        for start in range(0, len(text), chunk_size):
            if await request.is_disconnected():
                return
            answer_sent = True
            yield encode_json_event('delta', {'content': text[start:start + chunk_size]})
            if start + chunk_size < len(text):
                await asyncio.sleep(0.035)
    checked = await visible_references(rag_references)
    if len(checked) != len(rag_references) and (payload.get('sql_stats') or {}).get('mode') == 'agent_nl2sql':
        answer = sql_answer or ''
        checked = []
        presentation = build_result_presentation(answer, payload.get('result_tables'))
        if answer:
            yield encode_json_event('replace', {'content': presentation.get('display_content', answer), 'rag_references': []})
    rag_references = checked
    if no_search_result or not answer.strip():
        if await request.is_disconnected():
            return
        answer = await generate_general_answer(
            client or get_client(), data['content'], options=data, namecode=namecode,
        )
        answer = answer or GENERAL_ANSWER_UNAVAILABLE_MESSAGE
        if await request.is_disconnected():
            return
        rag_references = []
        if answer_sent:
            yield encode_json_event('replace', {'content': answer, 'rag_references': []})
        else:
            yield encode_json_event('delta', {'content': answer})
    if answer:
        await run_in_threadpool(
            session_service.save_message,
            session_id, 'assistant', answer,
            extra={
                'elapsed_seconds': round(clock() - started_at, 2),
                'sql_stats': payload.get('sql_stats'),
                **payload.get('turn_metadata', {}),
                'rag_stats': payload.get('rag_stats'),
                'token_usage': token_usage,
                'mode': 'search',
                'rag_references': rag_references,
                'attachments': payload.get('attachments') or attachments,
                **presentation,
            },
        )
    await run_in_threadpool(
        session_service.bind_user_session,
        namecode or default_name_code,
        session_id,
        str(data.get('session_name', '')).strip(),
        'search',
        data.get('sql_mode'),
    )
    done = {
        'session_id': session_id,
        'message_count': await run_in_threadpool(session_service.message_count, session_id),
        'sql_stats': payload.get('sql_stats'),
        'rag_stats': payload.get('rag_stats'),
        'token_usage': token_usage,
        'rag_references': rag_references,
        'attachments': payload.get('attachments') or attachments,
    }
    if presentation:
        done['content'] = answer
    yield encode_json_event('done', done)

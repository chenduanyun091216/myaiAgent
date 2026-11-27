"""会话模型生成调用与耗时统计。"""

import asyncio
import logging
import time

from models.chat.prompt_messages import build_template_messages
from models.chat.modes import resolve_request_modes
from models.chat.sse import encode_json_event
from models.exceptions import TemplateNotFoundException
from utils.async_boundary import await_complete

logger = logging.getLogger(__name__)


async def prepare_chat_generation_input(
    *, template_id, llm_history, injected_content, rag_system_prompt,
    has_attachment_context, template_options, requested_temperature,
    requested_top_p, load_template, add_attachment_policy,
):
    """Build model messages and resolve optional template generation defaults."""
    if template_id:
        template = await load_template(template_id)
        if not template:
            raise TemplateNotFoundException(template_id)
        messages = build_template_messages(
            template['prompt'], llm_history,
            injected_content=injected_content,
            rag_system_prompt=rag_system_prompt,
            has_attachment_context=has_attachment_context,
            add_attachment_policy=add_attachment_policy,
        )
        temperature = template_options.get('temperature', template.get('temperature'))
        top_p = template_options.get('top_p', template.get('top_p'))
    else:
        messages = llm_history
        temperature = requested_temperature
        top_p = requested_top_p

    return messages, temperature, top_p


async def generate_chat_answer(
    request, client, *, assistant_content, result, generation_stats, template_id,
    llm_history, injected_content, rag_system_prompt, has_attachment_context,
    template_options, requested_temperature, requested_top_p, presence_penalty,
    use_cache, namecode, load_template, add_attachment_policy, await_with_disconnect,
    prompt_log_node=None,
):
    """Resolve optional template settings and generate the missing assistant answer."""
    if assistant_content:
        return assistant_content, result, generation_stats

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

    result, generation_stats = await generate_chat_completion(
        request, client,
        messages=messages,
        presence_penalty=presence_penalty,
        use_cache=use_cache,
        temperature=temperature,
        top_p=top_p,
        namecode=namecode,
        await_with_disconnect=await_with_disconnect,
        prompt_log_node=prompt_log_node,
    )
    if result.get('success'):
        choices = (result.get('data', {}) or {}).get('choices', [])
        assistant_content = choices[0].get('message', {}).get('content', "") if choices else ""
    return assistant_content, result, generation_stats


async def generate_chat_completion(
    request, client, *, messages, presence_penalty, use_cache, temperature,
    top_p, namecode, await_with_disconnect, clock=time.perf_counter,
    prompt_log_node=None,
):
    """执行一个非流式聊天生成请求并返回原始结果及状态耗时。"""
    started = clock()
    if prompt_log_node:
        from models.chat.query_prompts import log_query_retrieval_prompt

        log_query_retrieval_prompt(prompt_log_node, messages)
    result = await await_with_disconnect(request, client.achat(
        messages=messages,
        stream=False,
        presence_penalty=presence_penalty,
        use_cache=use_cache,
        temperature=temperature,
        top_p=top_p,
        namecode=namecode,
    ))
    stats = {
        "status": "ok" if result.get("success") else "failed",
        "total_ms": round((clock() - started) * 1000),
    }
    return result, stats


async def prepare_stream_generation(
    session_service, messages, has_attachment_context, manager_user, data, *,
    default_name_code, default_mode, default_sql_mode, add_attachment_policy,
    load_template, run_in_threadpool,
):
    """Prepare direct-stream model input and keep session/template ordering stable."""
    if has_attachment_context:
        messages = add_attachment_policy(messages)

    name_code = str(
        (manager_user.get("username") if manager_user else None)
        or data.get('name_code', '') or data.get('namecode', '') or default_name_code
    ).strip()
    if name_code:
        mode, sql_mode = resolve_request_modes(
            data, default_mode=default_mode, default_sql_mode=default_sql_mode,
        )
        await run_in_threadpool(
            session_service.bind_user_session,
            name_code, data.get('session_id'), str(data.get('session_name', '')).strip(),
            mode, sql_mode,
        )

    template_id = data.get('template_id')
    if template_id:
        template = await load_template(template_id)
        if not template:
            raise TemplateNotFoundException(template_id)
        messages.insert(0, {'role': 'system', 'content': template['prompt']})
        temperature = data.get('temperature', template.get('temperature'))
        top_p = data.get('top_p', template.get('top_p'))
    else:
        temperature, top_p = data.get('temperature'), data.get('top_p')

    return messages, name_code, temperature, top_p


async def stream_llm_answer(
    request,
    client,
    messages,
    *,
    session_service,
    session_id,
    started_at,
    presence_penalty,
    temperature,
    top_p,
    namecode,
    attachments,
    run_in_threadpool,
    clock=time.perf_counter,
    mode='llm',
    turn_metadata=None,
):
    """Stream a direct LLM turn and persist completed or disconnected output."""
    answer = []
    token_usage = None
    generation_started_at = None
    generation_finished_at = None
    disconnected = False
    try:
        async for chunk in client.astream(
            messages,
            presence_penalty=presence_penalty,
            temperature=temperature,
            top_p=top_p,
            namecode=namecode,
        ):
            if await request.is_disconnected():
                disconnected = True
                break
            if chunk.get('type') == 'text':
                chunk_content = str(chunk.get('content') or '')
                if not chunk_content:
                    continue
                if generation_started_at is None:
                    generation_started_at = clock()
                generation_finished_at = clock()
                answer.append(chunk_content)
                yield encode_json_event('delta', {'content': chunk_content})
            elif chunk.get('type') == 'usage':
                token_usage = chunk.get('usage') or token_usage
                yield encode_json_event('usage', token_usage)
            elif chunk.get('type') == 'error':
                yield encode_json_event('error', {'message': chunk['error']})
                return
    except asyncio.CancelledError:
        disconnected = True
        raise
    finally:
        generation_seconds = (
            round(generation_finished_at - generation_started_at, 3)
            if generation_started_at is not None and generation_finished_at is not None else None
        )
        if disconnected and answer:
            partial = ''.join(answer)
            try:
                await await_complete(run_in_threadpool(
                    session_service.save_message,
                    session_id, 'assistant', partial,
                    extra={
                        'elapsed_seconds': round(clock() - started_at, 2),
                        'stream': True,
                        'stopped': True,
                        **(turn_metadata or {}),
                        'token_usage': token_usage,
                        'generation_seconds': generation_seconds,
                    },
                ))
            except Exception:
                logger.exception('保存已停止的流式回答失败，session_id=%s', session_id)
    if disconnected:
        return
    assistant = ''.join(answer)
    if assistant:
        if not await run_in_threadpool(
            session_service.save_message,
            session_id, 'assistant', assistant,
            extra={
                'elapsed_seconds': round(clock() - started_at, 2),
                'generation_seconds': generation_seconds,
                'stream': True,
                'token_usage': token_usage,
                'mode': mode,
                **(turn_metadata or {}),
            },
        ):
            yield encode_json_event('error', {'message': '会话存储服务暂时不可用'})
            return
    done = {
        'session_id': session_id,
        'message_count': await run_in_threadpool(session_service.message_count, session_id),
        'token_usage': token_usage,
        'generation_seconds': generation_seconds,
        'attachments': attachments,
    }
    yield encode_json_event('done', done)

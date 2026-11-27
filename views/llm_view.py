from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from client.llm_client import get_llm_client
from utils.request_validator import RequestValidator
from models.manager.config import get_app_config
from starlette.concurrency import run_in_threadpool

llm_router = APIRouter(prefix='/myai/apijson/llm')

@llm_router.post('/chat')
async def chat(request: Request):
    """标准聊天接口，直接返回底层 LLM 的原始结果。"""
    data = await RequestValidator.json_body(request)
    messages = RequestValidator.required_messages(data)
    system_prompt = (await run_in_threadpool(get_app_config)).get("system_prompt", "")
    if system_prompt and not any(message.get("role") == "system" for message in messages):
        messages = [{"role": "system", "content": system_prompt}] + messages

    client = get_llm_client()
    result = await client.achat(
        messages=messages,
        stream=data.get('stream', False),
        presence_penalty=data.get('presence_penalty', 1),
        use_cache=data.get('use_cache', False),
        temperature=data.get('temperature'),
        top_p=data.get('top_p'),
        namecode=data.get('namecode'),
    )

    status_code = 200 if result['success'] else 500
    return JSONResponse(result, status_code=status_code)


@llm_router.post('/simple_chat')
async def simple_chat(request: Request):
    """最简聊天接口，输入纯文本，返回纯文本内容。"""
    data = await RequestValidator.json_body(request)
    content = RequestValidator.required_str(data, 'content')

    kwargs = RequestValidator.optional_kwargs(data, 'temperature', 'top_p', 'presence_penalty', 'use_cache', 'namecode')
    system_prompt = (await run_in_threadpool(get_app_config)).get("system_prompt", "")
    if system_prompt:
        result = await get_llm_client().achat_with_system_prompt(content, system_prompt=system_prompt, **kwargs)
        if result.get("success"):
            choices = (result.get("data", {}) or {}).get("choices", [])
            answer = choices[0].get("message", {}).get("content", "") if choices else ""
            result = {**result, "content": answer}
    else:
        result = await get_llm_client().asimple_chat(content, **kwargs)

    return {
        "success": result.get('success', False),
        "content": result.get('content', ''),
        "error": result.get('error'),
        "from_cache": result.get('from_cache', False),
    }

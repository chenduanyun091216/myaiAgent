import asyncio
import copy
import json
import logging
import time
from typing import List, Dict, Any, AsyncIterator

import httpx
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from config import config
from models.cache.service import CacheService
from models.llm.json_format import JsonFormatValidator
from models.llm.templates import PromptTemplateService
from models.llm.async_templates import AsyncPromptTemplateReader
from models.llm.usage import record_llm_usage, arecord_llm_usage
from agent.llm_gate import wait_for_llm_slot, wait_for_llm_slot_async, mark_llm_slot_done
from client.async_resources import async_http_client, current_resources
from utils.async_boundary import await_complete, run_sync_complete

logger = logging.getLogger(__name__)
_TRANSIENT_LLM_STATUSES = {429, 500, 502, 503, 504}


def _llm_retry_delay(attempt):
    base = max(0.0, float(config.LLM_REQUEST_BACKOFF_BASE))
    maximum = max(0.0, float(config.LLM_REQUEST_BACKOFF_MAX))
    return min(base * (2 ** attempt), maximum)

# 复用 HTTP 连接，避免文件描述符泄漏
_http_session = requests.Session()
_http_adapter = HTTPAdapter(
    pool_connections=10,
    pool_maxsize=20,
    max_retries=Retry(total=1, backoff_factor=0.5, allowed_methods={"POST"}),
)
_http_session.mount("https://", _http_adapter)
_http_session.mount("http://", _http_adapter)


def _schedule_llm_usage(model, response_data=None, success=False, namecode=None):
    # Finish the usage transaction before the worker/request can exit.
    return record_llm_usage(model, response_data, success, namecode)


async def _finish_async_usage(model, response_data, success, namecode):
    resources = current_resources()
    if resources is not None and resources.kind != 'web':
        # Workflow loops retain their synchronous persistence boundary. Creating
        # a business pool per run would multiply the process connection budget.
        return await run_sync_complete(_schedule_llm_usage, model, response_data, success, namecode)
    return await arecord_llm_usage(model, response_data, success, namecode)


def _stream_chunks_from_payload(payload: str):
    """将一个完整 SSE data 事件转换为统一的流式片段。"""
    if payload == '[DONE]':
        return None, [{'type': 'done'}]
    try:
        event = json.loads(payload)
    except json.JSONDecodeError:
        return None, [{'type': 'text', 'content': payload}]

    choices = event.get('choices') or []
    delta = (choices[0].get('delta') or {}) if choices else {}
    content = (delta.get('content') or (choices[0].get('message') or {}).get('content', '')) if choices else ''
    if not content:
        nested = event.get('eventdata') or event.get('data') or {}
        if isinstance(nested, str):
            try:
                nested = json.loads(nested)
            except json.JSONDecodeError:
                content = nested
        if isinstance(nested, dict):
            content = nested.get('content') or nested.get('text') or (nested.get('delta') or {}).get('content', '')
        content = content or event.get('content') or event.get('text') or ''

    chunks = []
    if content:
        chunks.append({'type': 'text', 'content': content})
    if delta.get('tool_calls'):
        chunks.append({'type': 'tool_calls', 'tool_calls': delta['tool_calls']})
    if event.get('usage'):
        chunks.append({'type': 'usage', 'usage': event['usage']})
    return event, chunks


async def _stream_payloads(response):
    lines = []
    async for line in response.aiter_lines():
        if line.startswith('data:'):
            lines.append(line[5:].lstrip())
        elif not line and lines:
            yield '\n'.join(lines)
            lines.clear()
    if lines:
        yield '\n'.join(lines)


def _stream_increment(content: str, emitted: str) -> str:
    """兼容少数上游每帧返回“截至当前的全文”而非 delta 的实现。"""
    if emitted and content.startswith(emitted):
        return content[len(emitted):]
    return content


class LLMClient:
    """大模型客户端基类，封装公共的 chat 流程"""

    _max_tokens_field = 'max_tokens'

    def __init__(self, base_url: str, api_key: str, model: str,
                 temperature: float = None, top_p: float = None,
                 timeout: int = 300):
        if temperature is None:
            temperature = config.LLM_TEMPERATURE
        if top_p is None:
            top_p = config.LLM_TOP_P
        self.base_url = base_url
        self.api_key = api_key
        self.model = model
        self.temperature = temperature
        self.top_p = top_p
        self.timeout = timeout
        self.endpoint = ''
        self.connection_id = None
        self._cache_service = CacheService()
        self._template_service = PromptTemplateService()

    # ─── hooks 供子类覆写 ─────────────────────────────

    def _build_headers(self) -> Dict[str, str]:
        return {
            'Content-Type': 'application/json;charset=utf-8',
            'Authorization': f'Bearer {self.api_key}',
        }

    def _build_payload(self, messages: List[Dict[str, str]], stream: bool,
                       presence_penalty: float, temperature: float, top_p: float) -> Dict[str, Any]:
        return {
            "model": self.model,
            "messages": messages,
            "stream": stream,
            "temperature": temperature,
            "top_p": top_p,
        }

    # ─── 核心 chat ────────────────────────────────────

    def chat(self, messages: List[Dict[str, str]], stream: bool = False,
             presence_penalty: float = 1, use_cache: bool = False,
             temperature: float = None, top_p: float = None, namecode: str = None,
             include_timings: bool = False, tools: list = None, max_tokens: int = None) -> Dict[str, Any]:
        """
        发送聊天请求，返回统一字典：
        { "success": bool, "data": dict | None, "error": str | None, "from_cache": bool }
        include_timings 为真时额外返回排队、HTTP 和用量记录耗时。
        """
        use_cache = use_cache and not self.connection_id
        actual_temp = temperature if temperature is not None else self.temperature
        actual_top_p = top_p if top_p is not None else self.top_p

        url = f"{self.base_url}{self.endpoint}"
        headers = self._build_headers()
        payload = self._build_payload(messages, stream, presence_penalty, actual_temp, actual_top_p)
        if max_tokens is not None:
            if not isinstance(max_tokens, int) or isinstance(max_tokens, bool) or max_tokens < 1:
                raise ValueError("max_tokens 必须是正整数")
            payload[self._max_tokens_field] = max_tokens
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        # 缓存命中检查
        if use_cache:
            request_hash = self._cache_service.compute_hash(self.endpoint, payload)
            cached = self._cache_service.get_cache(request_hash)
            if cached is not None:  # get_cache 已设置 from_cache=True
                return {
                    "success": True,
                    "data": cached['response_data'],
                    "error": None,
                    "from_cache": True,
                    **({"timings": {"queue_ms": 0, "http_ms": 0, "usage_ms": 0,
                                    "total_ms": 0, "from_cache": True}} if include_timings else {}),
                }

        # 实际请求（LLM 请求治理：全局互斥 + 最小间隔，见 agent/llm_gate.py）
        # 多用户并发普通对话同样会撞网关「在途并发 ≤1」限制，需与 SQL 引擎统一治理；
        # finally 必须释放占位，否则后续请求永久排队。
        request_started = time.monotonic()
        wait_for_llm_slot()
        slot_acquired = time.monotonic()
        gateway_done = None
        timings = {}
        response_data = None
        success = False
        try:
            response = _http_session.post(url, headers=headers, json=payload, timeout=(10, self.timeout))
            gateway_done = time.monotonic()
            response.raise_for_status()
            response_data = response.json()
            success = True

            if use_cache:
                request_hash = self._cache_service.compute_hash(self.endpoint, payload)
                saved = self._cache_service.save_cache(
                    request_hash=request_hash,
                    api_endpoint=self.endpoint,
                    request_params=payload,
                    response_data=response_data,
                )
                if saved:
                    logger.info("缓存保存成功")
                else:
                    logger.warning("缓存保存失败")

            return {"success": True, "data": response_data, "error": None, "from_cache": False,
                    **({"timings": timings} if include_timings else {})}

        except requests.exceptions.Timeout:
            return {"success": False, "data": None, "error": "请求超时，请稍后重试", "from_cache": False,
                    **({"timings": timings} if include_timings else {})}
        except requests.exceptions.HTTPError as e:
            return {"success": False, "data": None,
                    "error": f"HTTP 错误: {e.response.status_code}", "from_cache": False,
                    **({"timings": timings} if include_timings else {})}
        except requests.exceptions.RequestException as e:
            return {"success": False, "data": None,
                    "error": f"网络请求失败（{type(e).__name__}）", "from_cache": False,
                    **({"timings": timings} if include_timings else {})}
        except Exception as e:
            return {"success": False, "data": None,
                    "error": f"模型处理失败（{type(e).__name__}）", "from_cache": False,
                    **({"timings": timings} if include_timings else {})}
        finally:
            mark_llm_slot_done()
            usage_started = time.monotonic()
            try:
                _schedule_llm_usage(self.connection_id or self.model, response_data, success, namecode)
            finally:
                finished = time.monotonic()
                if include_timings:
                    timings.update({
                        "queue_ms": round((slot_acquired - request_started) * 1000, 2),
                        "http_ms": round(((gateway_done or usage_started) - slot_acquired) * 1000, 2),
                        "usage_ms": round((finished - usage_started) * 1000, 2),
                        "total_ms": round((finished - request_started) * 1000, 2),
                    })
                if namecode == 'database_workbench_ai_sql':
                    logger.info('AI SQL LLM performance metrics=%s', {
                        'queue_ms': round((slot_acquired - request_started) * 1000, 2),
                        'gateway_ms': round(((gateway_done or usage_started) - slot_acquired) * 1000, 2),
                        'usage_record_ms': round((finished - usage_started) * 1000, 2),
                        'total_ms': round((finished - request_started) * 1000, 2),
                        'success': success,
                    })

    async def achat(self, messages: List[Dict[str, str]], stream: bool = False,
                    presence_penalty: float = 1, use_cache: bool = False,
                    temperature: float = None, top_p: float = None, namecode: str = None,
                    tools: list = None, max_tokens: int = None, max_retries: int = None) -> Dict[str, Any]:
        """
        异步发送聊天请求，避免 LLM HTTP 调用阻塞 FastAPI 事件循环。
        """
        started = time.perf_counter()
        timings = {"cache_lookup_ms": 0.0, "cache_save_ms": 0.0, "queue_ms": 0.0,
                   "http_ms": 0.0, "usage_ms": 0.0, "from_cache": False}
        use_cache = use_cache and not self.connection_id
        actual_temp = temperature if temperature is not None else self.temperature
        actual_top_p = top_p if top_p is not None else self.top_p

        url = f"{self.base_url}{self.endpoint}"
        headers = self._build_headers()
        payload = self._build_payload(messages, stream, presence_penalty, actual_temp, actual_top_p)

        if max_tokens is not None:
            if not isinstance(max_tokens, int) or isinstance(max_tokens, bool) or max_tokens < 1:
                raise ValueError("max_tokens 必须是正整数")
            payload[self._max_tokens_field] = max_tokens
        if tools:
            payload['tools'] = tools
            payload['tool_choice'] = 'auto'

        if use_cache:
            stage_started = time.perf_counter()
            request_hash = self._cache_service.compute_hash(self.endpoint, payload)
            cached = await self._cache_service.aget_cache(request_hash)
            timings["cache_lookup_ms"] = round((time.perf_counter() - stage_started) * 1000, 2)
            if cached is not None:
                timings.update(from_cache=True, total_ms=round((time.perf_counter() - started) * 1000, 2))
                usage = cached['response_data'].get('usage') or {}
                timings.update({key: usage.get(key) for key in ('prompt_tokens', 'completion_tokens', 'total_tokens')})
                logger.info("LLM performance model=%s metrics=%s", self.model, timings)
                return {
                    "success": True,
                    "data": cached['response_data'],
                    "error": None,
                    "from_cache": True,
                    "timings": timings,
                }

        # 实际请求（LLM 请求治理：全局互斥 + 最小间隔，与 chat()/SQL 引擎统一；
        # 使用可取消的异步排队，避免取消后泄漏在途名额）
        request_started = time.monotonic()
        try:
            stage_started = time.perf_counter()
            async with asyncio.timeout(self.timeout):
                await wait_for_llm_slot_async()
            timings["queue_ms"] = round((time.perf_counter() - stage_started) * 1000, 2)
        except TimeoutError:
            timings.update(queue_ms=round((time.perf_counter() - stage_started) * 1000, 2),
                           total_ms=round((time.perf_counter() - started) * 1000, 2))
            logger.info("LLM performance model=%s metrics=%s", self.model, timings)
            return {"success": False, "data": None, "error": "大模型排队超时，请稍后重试", "from_cache": False, "timings": timings}
        response_data = None
        success = False
        last_transient_status = None
        try:
            stage_started = time.perf_counter()
            timeout = httpx.Timeout(self.timeout, connect=config.LLM_CONNECT_TIMEOUT)
            try:
                retry_limit = max(0, int(config.LLM_REQUEST_MAX_RETRIES if max_retries is None else max_retries))
                remaining = max(0.001, self.timeout - (time.monotonic() - request_started))
                # Include pool initialization, retries and body reads in one deadline.
                async with asyncio.timeout(remaining):
                    async with async_http_client('llm', timeout=timeout) as client:
                        for attempt in range(retry_limit + 1):
                            response = await client.post(url, headers=headers, json=payload, timeout=timeout)
                            if response.status_code in _TRANSIENT_LLM_STATUSES:
                                last_transient_status = response.status_code
                            if response.status_code not in _TRANSIENT_LLM_STATUSES or attempt >= retry_limit:
                                break
                            delay = _llm_retry_delay(attempt)
                            logger.warning(
                                "LLM transient response model=%s status=%d retry=%d/%d delay=%.2fs",
                                self.model, response.status_code, attempt + 1, retry_limit, delay,
                            )
                            await asyncio.sleep(delay)
            finally:
                timings["http_ms"] = round((time.perf_counter() - stage_started) * 1000, 2)
            response.raise_for_status()
            response_data = response.json()
            success = True
            usage = response_data.get('usage') or {}
            timings.update({key: usage.get(key) for key in ('prompt_tokens', 'completion_tokens', 'total_tokens')})

            if use_cache:
                stage_started = time.perf_counter()
                request_hash = self._cache_service.compute_hash(self.endpoint, payload)
                saved = await self._cache_service.asave_cache(
                    request_hash,
                    self.endpoint,
                    payload,
                    response_data,
                )
                timings["cache_save_ms"] = round((time.perf_counter() - stage_started) * 1000, 2)
                if saved:
                    logger.info("缓存保存成功")
                else:
                    logger.warning("缓存保存失败")

            return {"success": True, "data": response_data, "error": None, "from_cache": False, "timings": timings}

        except httpx.TimeoutException:
            error = f"大模型服务繁忙（最近 HTTP {last_transient_status}），请求超时，请稍后重试" if last_transient_status else "请求超时，请稍后重试"
            return {"success": False, "data": None, "error": error, "from_cache": False, "timings": timings}
        except TimeoutError:
            error = f"大模型服务繁忙（最近 HTTP {last_transient_status}），请求超时，请稍后重试" if last_transient_status else "请求超时，请稍后重试"
            return {"success": False, "data": None, "error": error, "from_cache": False, "timings": timings}
        except httpx.HTTPStatusError as e:
            if e.response.status_code in _TRANSIENT_LLM_STATUSES and max_retries != 0:
                error = f"大模型服务繁忙（HTTP {e.response.status_code}），已重试，请稍后重试"
                return {"success": False, "data": None, "error": error, "from_cache": False, "timings": timings}
            return {"success": False, "data": None,
                    "error": f"HTTP 错误: {e.response.status_code}", "from_cache": False, "timings": timings}
        except httpx.RequestError as e:
            return {"success": False, "data": None,
                    "error": f"网络请求失败（{type(e).__name__}）", "from_cache": False, "timings": timings}
        except Exception as e:
            return {"success": False, "data": None,
                    "error": f"模型处理失败（{type(e).__name__}）", "from_cache": False, "timings": timings}
        finally:
            mark_llm_slot_done()
            stage_started = time.perf_counter()
            try:
                await await_complete(_finish_async_usage(self.connection_id or self.model, response_data, success, namecode))
            finally:
                timings["usage_ms"] = round((time.perf_counter() - stage_started) * 1000, 2)
                timings["total_ms"] = round((time.perf_counter() - started) * 1000, 2)
                logger.info("LLM performance model=%s metrics=%s", self.model, timings)

    async def astream(self, messages: List[Dict[str, str]], presence_penalty: float = 1,
                      temperature: float = None, top_p: float = None,
                      namecode: str = None, tools: list = None) -> AsyncIterator[Dict[str, Any]]:
        """以 SSE 事件迭代上游流式响应；不改变现有 achat/chat 行为。"""
        actual_temp = temperature if temperature is not None else self.temperature
        actual_top_p = top_p if top_p is not None else self.top_p
        payload = self._build_payload(messages, True, presence_penalty, actual_temp, actual_top_p)
        if tools:
            payload['tools'] = tools
            payload['tool_choice'] = 'auto'
        url = f"{self.base_url}{self.endpoint}"
        response_data = None
        success = False
        emitted = ''
        last_transient_status = None
        request_started = time.monotonic()
        try:
            async with asyncio.timeout(self.timeout):
                await wait_for_llm_slot_async()
        except TimeoutError:
            yield {"type": "error", "error": "大模型排队超时，请稍后重试"}
            return
        try:
            timeout = httpx.Timeout(self.timeout, connect=config.LLM_CONNECT_TIMEOUT)
            # Stream heartbeats reset HTTPX's idle timeout; retain the original request deadline.
            remaining = max(0.001, self.timeout - (time.monotonic() - request_started))
            async with asyncio.timeout(remaining):
                retry_limit = max(0, int(config.LLM_REQUEST_MAX_RETRIES))
                for attempt in range(retry_limit + 1):
                    retry_delay = None
                    async with async_http_client('llm', timeout=timeout) as client:
                        headers = {**self._build_headers(), 'Accept': 'text/event-stream'}
                        async with client.stream('POST', url, headers=headers, json=payload, timeout=timeout) as response:
                            if response.status_code in _TRANSIENT_LLM_STATUSES:
                                last_transient_status = response.status_code
                            if response.status_code in _TRANSIENT_LLM_STATUSES and attempt < retry_limit:
                                retry_delay = _llm_retry_delay(attempt)
                                await response.aread()
                            else:
                                response.raise_for_status()
                                finished = False
                                async for raw in _stream_payloads(response):
                                    event, chunks = _stream_chunks_from_payload(raw)
                                    choices = (event or {}).get('choices') or []
                                    choice = choices[0] if choices else {}
                                    if event is not None:
                                        response_data = event
                                    if choice.get('finish_reason'):
                                        finished = True
                                    for chunk in chunks:
                                        if chunk['type'] == 'text':
                                            content = chunk['content']
                                            if config.LLM_STREAM_CUMULATIVE or 'delta' not in choice:
                                                content = _stream_increment(content, emitted)
                                            if not content:
                                                continue
                                            emitted += content
                                            chunk = {**chunk, 'content': content}
                                        if chunk['type'] == 'done':
                                            success = True
                                            yield chunk
                                            return
                                        yield chunk
                                if finished:
                                    success = True
                                    yield {'type': 'done'}
                                else:
                                    yield {'type': 'error', 'error': '模型响应提前结束，请重试'}
                    if retry_delay is None:
                        break
                    logger.warning(
                        "LLM stream transient response model=%s status=%d retry=%d/%d delay=%.2fs",
                        self.model, response.status_code, attempt + 1, retry_limit, retry_delay,
                    )
                    await asyncio.sleep(retry_delay)
        except TimeoutError:
            error = f"大模型服务繁忙（最近 HTTP {last_transient_status}），请求超时，请稍后重试" if last_transient_status else '大模型响应超时，请稍后重试'
            yield {'type': 'error', 'error': error}
        except httpx.HTTPStatusError as exc:
            error = f"大模型服务繁忙（HTTP {exc.response.status_code}），已重试，请稍后重试" if exc.response.status_code in _TRANSIENT_LLM_STATUSES else f"模型端返回 HTTP {exc.response.status_code}"
            yield {'type': 'error', 'error': error}
        except httpx.TimeoutException:
            error = f"大模型服务繁忙（最近 HTTP {last_transient_status}），请求超时，请稍后重试" if last_transient_status else '大模型响应超时，请稍后重试'
            yield {'type': 'error', 'error': error}
        except httpx.RequestError as exc:
            yield {'type': 'error', 'error': f'模型连接失败（{type(exc).__name__}）'}
        finally:
            mark_llm_slot_done()
            await await_complete(_finish_async_usage(self.connection_id or self.model, response_data, success, namecode))

    # ─── 便捷方法 ────────────────────────────────────

    async def achat_with_system_prompt(self, user_content: str, system_prompt: str = None,
                                       stream: bool = False, presence_penalty: float = 1,
                                       use_cache: bool = False, **kwargs) -> Dict[str, Any]:
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": user_content})

        return await self.achat(
            messages=messages, stream=stream,
            presence_penalty=presence_penalty, use_cache=use_cache,
            temperature=kwargs.get('temperature'),
            top_p=kwargs.get('top_p'),
            namecode=kwargs.get('namecode'),
        )

    async def achat_with_template(self, user_input: str, template_id: str = None,
                                  template_data: dict = None,
                                  stream: bool = False, presence_penalty: float = 1,
                                  use_cache: bool = False, **kwargs) -> Dict[str, Any]:
        template = template_data
        expected_format = 'text'
        if template is None and template_id:
            template = await AsyncPromptTemplateReader().get_template_by_identifier(template_id)
        if template:
            expected_format = template.get('expected_response_format', 'text')

        final_kwargs = {}
        if template:
            system_prompt = template['prompt']
            if 'temperature' not in kwargs and template['temperature'] is not None:
                final_kwargs['temperature'] = template['temperature']
            else:
                final_kwargs['temperature'] = kwargs.get('temperature', self.temperature)
            if 'top_p' not in kwargs and template['top_p'] is not None:
                final_kwargs['top_p'] = template['top_p']
            else:
                final_kwargs['top_p'] = kwargs.get('top_p', self.top_p)
        else:
            system_prompt = None
            final_kwargs['temperature'] = kwargs.get('temperature', self.temperature)
            final_kwargs['top_p'] = kwargs.get('top_p', self.top_p)
        final_kwargs.update(kwargs)

        result = await self.achat_with_system_prompt(
            user_content=user_input, system_prompt=system_prompt,
            stream=stream, presence_penalty=presence_penalty,
            use_cache=use_cache, **final_kwargs)

        if expected_format.lower() == 'json' and result.get('success'):
            data = copy.deepcopy(result.get('data', {}))
            result['data'] = data
            choices = data.get('choices', [])
            if choices:
                message = choices[0].get('message', {})
                content = message.get('content', '')
                try:
                    message['content'] = json.loads(content)
                except json.JSONDecodeError:
                    try:
                        sanitized = JsonFormatValidator.sanitize_json_string(content)
                        message['content'] = json.loads(sanitized)
                    except (json.JSONDecodeError, TypeError):
                        logger.warning("JSON格式修复失败，保留原始内容: %s...", content[:100])

        result['template_used'] = template is not None
        if template:
            result['template_identifier'] = template_id
            result['expected_format'] = expected_format
        return result

    def simple_chat(self, content: str, **kwargs) -> Dict[str, Any]:
        messages = [{"role": "user", "content": content}]
        result = self.chat(messages=messages, **kwargs)
        final = {"success": result.get('success', False), "error": result.get('error'),
                 "from_cache": result.get('from_cache', False)}
        if result['success']:
            choices = (result.get('data', {}) or {}).get('choices', [])
            final["content"] = choices[0]['message']['content'] if choices else ""
        else:
            final["content"] = f"错误: {result.get('error', '未知错误')}"
        return final

    async def asimple_chat(self, content: str, **kwargs) -> Dict[str, Any]:
        messages = [{"role": "user", "content": content}]
        result = await self.achat(messages=messages, **kwargs)
        final = {"success": result.get('success', False), "error": result.get('error'),
                 "from_cache": result.get('from_cache', False)}
        if result['success']:
            choices = (result.get('data', {}) or {}).get('choices', [])
            final["content"] = choices[0]['message']['content'] if choices else ""
        else:
            final["content"] = f"错误: {result.get('error', '未知错误')}"
        return final


class ConfiguredLLMClient(LLMClient):
    """OpenAI-compatible Chat Completions using a saved connection revision."""

    def __init__(self, connection):
        settings = connection.settings
        super().__init__(settings['base_url'], connection.secret, settings['model'], timeout=config.LLM_TIMEOUT)
        self.endpoint = '/chat/completions'
        self.connection_id = connection.id
        self.connection_version = connection.version
        self.settings = settings
        self.connection = connection

    def _build_payload(self, messages, stream, presence_penalty, temperature, top_p):
        from models.chat.native_attachments import model_messages
        payload = super()._build_payload(model_messages(messages), stream, presence_penalty, temperature, top_p)
        if self.settings['provider'] == 'deepseek':
            thinking = self.settings['thinking']
            payload['thinking'] = {'type': 'disabled' if thinking == 'disabled' else 'enabled'}
            if thinking != 'disabled':
                payload['reasoning_effort'] = thinking
        if stream:
            payload['stream_options'] = {'include_usage': True}
        return payload


def get_llm_client(model=None, *, role='chat') -> LLMClient:
    from models.exceptions import InvalidRequestException
    from models.manager.connections import resolve_model

    try:
        connection = resolve_model(model, role=role)
    except ValueError as error:
        raise InvalidRequestException(str(error)) from None
    return ConfiguredLLMClient(connection)

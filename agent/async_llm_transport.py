"""Native HTTP transport for LangChain/OpenAI while preserving LLM admission."""
import asyncio
import json
import logging
import time

import httpx

from agent.llm_gate import wait_for_llm_slot_async, mark_llm_slot_done
from client.async_resources import current_resources
from config import config
from models.llm.usage import arecord_llm_usage, record_llm_usage
from utils.async_boundary import await_complete, call_service

logger = logging.getLogger(__name__)


async def _record(model, data, success):
    resources = current_resources()
    if resources is not None and resources.kind == 'web':
        await arecord_llm_usage(model, data, success)
    else:
        await call_service(record_llm_usage, model, data, success)


class _GatedStream(httpx.AsyncByteStream):
    def __init__(self, stream, namespace, model, request, deadline, on_close):
        self.stream, self.namespace, self.model = stream, namespace, model
        self.request, self.deadline, self.on_close = request, deadline, on_close
        self.closed = self.completed = False
        self.buffer = b''
        self.usage = None

    async def __aiter__(self):
        try:
            iterator = aiter(self.stream)
            while True:
                if asyncio.get_running_loop().time() >= self.deadline:
                    raise TimeoutError('LLM response deadline exceeded')
                try:
                    async with asyncio.timeout_at(self.deadline):
                        chunk = await anext(iterator)
                except StopAsyncIteration:
                    break
                self.buffer += chunk
                while b'\n' in self.buffer:
                    line, self.buffer = self.buffer.split(b'\n', 1)
                    if not line.startswith(b'data:'):
                        continue
                    try:
                        event = json.loads(line[5:])
                    except (ValueError, UnicodeDecodeError):
                        continue
                    if isinstance(event, dict) and isinstance(event.get('usage'), dict):
                        self.usage = {'usage': event['usage']}
                if len(self.buffer) > 1024 * 1024:
                    self.buffer = b''
                yield chunk
            self.completed = True
        except TimeoutError as exc:
            raise httpx.ReadTimeout('LLM response deadline exceeded', request=self.request) from exc
        finally:
            await self.aclose()

    async def aclose(self):
        if self.closed:
            return
        self.closed = True
        try:
            await await_complete(self.stream.aclose())
        finally:
            self.on_close(self)
            mark_llm_slot_done(self.namespace)
            await await_complete(_record(self.model, self.usage, self.completed))


class GatedAsyncTransport(httpx.AsyncBaseTransport):
    def __init__(self, upstream):
        self.upstream = upstream
        self.namespace = 'default'
        self.streams = set()

    async def handle_async_request(self, request):
        interval = config.LLM_REQUEST_MIN_INTERVAL
        duration = request.extensions.get('timeout', {}).get('read')
        deadline = asyncio.get_running_loop().time() + float(duration if duration is not None else config.LLM_TIMEOUT)
        acquired = transferred = False
        response = usage = None
        try:
            async with asyncio.timeout_at(deadline):
                await wait_for_llm_slot_async(self.namespace, interval, None)
                acquired = True
                started = time.perf_counter()
                usage = (None, None, False)
                response = await self.upstream.send(request, stream=True)
                logger.debug('Agent LLM upstream: %s -> %d (%d ms)', request.method, response.status_code,
                             round((time.perf_counter() - started) * 1000))
                try:
                    payload = json.loads(request.content)
                except (TypeError, ValueError):
                    payload = {}
                model = payload.get('model') if isinstance(payload, dict) else None
                success = response.status_code < 400
                if (isinstance(payload, dict) and payload.get('stream') is True and success
                        and response.headers.get('content-type', '').split(';')[0].strip().lower() == 'text/event-stream'):
                    stream = _GatedStream(response.stream, self.namespace, model, request, deadline, self.streams.discard)
                    self.streams.add(stream)
                    response.stream = stream
                    transferred = True
                    return response
                await response.aread()
                try:
                    data = response.json() if success else None
                except (TypeError, ValueError):
                    model, data = None, None
                usage = (model, data, success)
                return response
        except TimeoutError as exc:
            raise httpx.ReadTimeout('LLM request deadline exceeded', request=request) from exc
        finally:
            if acquired and not transferred:
                try:
                    if response is not None:
                        await await_complete(response.aclose())
                finally:
                    mark_llm_slot_done(self.namespace)
                    if usage is not None:
                        await await_complete(_record(*usage))

    async def aclose(self):
        for stream in tuple(self.streams):
            try:
                await stream.aclose()
            except Exception as exc:
                logger.warning('Agent LLM stream cleanup failed: %s', type(exc).__name__)

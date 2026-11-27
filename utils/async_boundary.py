"""Retain a synchronous operation's capacity and cleanup until it really stops."""
import asyncio
import inspect
from starlette.concurrency import run_in_threadpool


async def call_service(function, *args, **kwargs):
    """Await an async adapter; isolate an explicitly retained sync adapter."""
    if inspect.iscoroutinefunction(function):
        return await function(*args, **kwargs)
    # Retained Web services keep the existing AnyIO limiter, rather than
    # accidentally increasing their concurrency to the default executor size.
    value = await await_complete(run_in_threadpool(function, *args, **kwargs))
    return await value if inspect.isawaitable(value) else value


async def run_sync_complete(function, *args, **kwargs):
    # Cancelling a thread future does not stop its transaction or file operation.
    # Keep the caller's admission slot occupied until the operation has finished.
    return await await_complete(asyncio.to_thread(function, *args, **kwargs))


async def await_complete(awaitable):
    """Finish owned cleanup even if the caller receives repeated cancellation."""
    task = asyncio.ensure_future(awaitable)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        if not task.cancelled():
            task.exception()
        raise

"""A request deadline shared by async orchestration and synchronous retrieval."""

import asyncio
import threading
import time
import uuid
import logging
from contextvars import ContextVar
from functools import wraps

from config import config

logger = logging.getLogger(__name__)

_current = ContextVar("rag_budget", default=None)


class RetrievalStopped(TimeoutError):
    pass


class RetrievalBudget:
    def __init__(self):
        self.trace_id = uuid.uuid4().hex
        self.deadline = time.monotonic() + max(0.01, config.RAG_TIMEOUT_SECONDS)
        self._cancelled = threading.Event()
        self._lock = threading.Lock()
        self._started = False

    def remaining(self):
        return max(0.0, self.deadline - time.monotonic())

    def check(self):
        if self._cancelled.is_set() or not self.remaining():
            raise RetrievalStopped("RAG retrieval stopped")

    def run(self, operation):
        with self._lock:
            self.check()
            self._started = True
        token = _current.set(self)
        try:
            result = operation()
            self.check()
            return result
        finally:
            _current.reset(token)

    def stop(self):
        with self._lock:
            self._cancelled.set()
            return self._started


def trace_id():
    budget = _current.get()
    return budget.trace_id if budget is not None else "-"


def checkpoint():
    budget = _current.get()
    if budget is not None:
        budget.check()


def bounded_retrieval(function):
    @wraps(function)
    def run(*args, **kwargs):
        if _current.get() is not None:
            return function(*args, **kwargs)
        return RetrievalBudget().run(lambda: function(*args, **kwargs))
    return run


async def await_retrieval(budget, submit, operation):
    """Drop late results while the worker keeps its capacity until it exits."""
    if not budget.remaining():
        logger.info("rag stage=wait trace_id=%s status=timeout phase=before_submit", budget.trace_id)
    budget.check()
    worker = asyncio.ensure_future(submit(budget.run, operation))

    def consume_result(task):
        if not task.cancelled():
            task.exception()

    worker.add_done_callback(consume_result)
    try:
        async with asyncio.timeout(budget.remaining()):
            return await asyncio.shield(worker)
    except (TimeoutError, asyncio.CancelledError) as exc:
        started = budget.stop()
        logger.info("rag stage=wait trace_id=%s status=%s worker_started=%s",
                    budget.trace_id, "cancelled" if isinstance(exc, asyncio.CancelledError) else "timeout", started)
        if not started:
            worker.cancel()
        raise

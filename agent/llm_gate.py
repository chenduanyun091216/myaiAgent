"""支持命名通道的进程级 LLM 请求节流器。

背景：生产 LLM 网关对同一出口 IP/key 的「在途并发」有限制——实测上一个请求
处理结束前发起的新请求必被拒（HTTP 500 + 内层 nginx 405）。agent 工具循环 /
nl2sql 决策循环的连环 LLM 调用（毫秒级背靠背，或多用户请求时间重叠）命中率极高。

默认通道沿用 LLM_REQUEST_MIN_INTERVAL；NL2SQL 使用独立命名通道，可分别配置
最小间隔和最大在途请求数，避免普通对话、sqlsearch 与 NL2SQL 互相排队。

用法：调用方必须在请求前 wait_for_llm_slot()，并用 try/finally 在请求结束
（成功或异常）后 mark_llm_slot_done()，否则后续请求会永久排队（死锁）。
线程安全；时间基于 time.monotonic()，不受系统时钟调整影响。
"""

import asyncio
import logging
import threading
import time

from config import config

logger = logging.getLogger(__name__)

class _GateState:
    def __init__(self):
        self.cond = threading.Condition()
        self.inflight = 0
        self.last_start = 0.0
        self.last_done = 0.0


_states = {}
_states_lock = threading.Lock()


def _state(namespace):
    key = str(namespace or "default")
    with _states_lock:
        return _states.setdefault(key, _GateState())


def wait_for_llm_slot(namespace="default", min_interval=None, max_concurrency=None):
    """发起 LLM 请求前调用：等待在途请求结束，并补齐最小间隔。"""
    interval = (
        getattr(config, "LLM_REQUEST_MIN_INTERVAL", 0.0)
        if min_interval is None else float(min_interval)
    )
    if max_concurrency is None:
        limit = 1 if interval > 0 else 0
    else:
        limit = max(0, int(max_concurrency))
    if interval <= 0 and limit <= 0:
        return
    state = _state(namespace)
    with state.cond:
        while True:
            wait = max(state.last_start, state.last_done) + interval - time.monotonic()
            if (limit <= 0 or state.inflight < limit) and wait <= 0:
                state.inflight += 1
                state.last_start = time.monotonic()
                return
            # Condition.wait 释放锁，避免同步节流睡眠阻塞异步调用的事件循环。
            state.cond.wait(timeout=max(.05, wait) if limit <= 0 or state.inflight < limit else None)

async def wait_for_llm_slot_async(namespace="default", min_interval=None, max_concurrency=None):
    """可取消的异步排队；和同步调用共享计数，不留下后台等待线程。"""
    interval = getattr(config, "LLM_REQUEST_MIN_INTERVAL", 0.0) if min_interval is None else float(min_interval)
    limit = (1 if interval > 0 else 0) if max_concurrency is None else max(0, int(max_concurrency))
    if interval <= 0 and limit <= 0:
        return
    state = _state(namespace)
    while True:
        with state.cond:
            wait = max(state.last_start, state.last_done) + interval - time.monotonic()
            if (limit <= 0 or state.inflight < limit) and wait <= 0:
                state.inflight += 1
                state.last_start = time.monotonic()
                return
        await asyncio.sleep(.05)


def mark_llm_slot_done(namespace="default"):
    """请求结束后调用（try/finally 中），释放在途占位，唤醒排队线程。"""
    state = _state(namespace)
    with state.cond:
        if state.inflight <= 0:
            return
        state.last_done = time.monotonic()
        state.inflight -= 1
        state.cond.notify_all()

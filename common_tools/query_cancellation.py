"""Cooperative cancellation for read-only SQL requests in the Manager."""

import hashlib
import logging
import re
import threading
import time

from client.redis_client import get_redis

logger = logging.getLogger(__name__)
_QUERY_ID_RE = re.compile(r'^[0-9a-f]{32}$')
_CANCEL_TTL = 120
_ACTIVE_LOCK = threading.Lock()
_ACTIVE_QUERIES = {}


class SqlQueryCancelled(RuntimeError):
    pass


class QueryCancellationUnavailable(RuntimeError):
    pass


def _validate_query_id(query_id):
    if not isinstance(query_id, str) or not _QUERY_ID_RE.fullmatch(query_id):
        raise ValueError('查询停止请求无效')
    return query_id


def query_cancel_key(username, query_id):
    query_id = _validate_query_id(query_id)
    owner = hashlib.sha256(str(username or '').encode('utf-8')).hexdigest()
    return f'myai:common-tools:sql-cancel:v1:{owner}:{query_id}'


class SqlQueryCancellation:
    def __init__(self, username, query_id, redis_client=None, poll_interval=0.1):
        self.username = str(username or '')
        self.query_id = _validate_query_id(query_id)
        self.key = query_cancel_key(self.username, self.query_id)
        self.redis = redis_client
        self.poll_interval = max(0.02, float(poll_interval))
        self._cancelled = threading.Event()
        self._stop = threading.Event()
        self._handler_lock = threading.Lock()
        self._cancel_handler = None
        self._handler_token = None
        self._last_cancel_attempt = 0.0
        self._thread = None
        self._registry_key = (self.username, self.query_id)

    @property
    def cancel_requested(self):
        return self._cancelled.is_set()

    def __enter__(self):
        with _ACTIVE_LOCK:
            if self._registry_key in _ACTIVE_QUERIES:
                raise RuntimeError('查询停止标识重复')
            _ACTIVE_QUERIES[self._registry_key] = self
        if self.redis is None:
            try:
                self.redis = get_redis(required=True)
            except Exception:
                self.redis = None
        self._thread = threading.Thread(target=self._watch, name='jxai-sql-cancel', daemon=True)
        self._thread.start()
        return self

    def __exit__(self, _exc_type, _exc, _traceback):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1)
        with _ACTIVE_LOCK:
            if _ACTIVE_QUERIES.get(self._registry_key) is self:
                del _ACTIVE_QUERIES[self._registry_key]
        if self.redis is not None:
            try:
                self.redis.delete(self.key)
            except Exception:
                pass

    def check(self):
        if not self.cancel_requested and self._read_cancel_flag():
            self._cancelled.set()
        if self.cancel_requested:
            raise SqlQueryCancelled('SQL 已停止')

    def attach(self, cancel_handler):
        token = object()
        with self._handler_lock:
            self._cancel_handler = cancel_handler
            self._handler_token = token
        return token

    def detach(self, token):
        with self._handler_lock:
            if self._handler_token is token:
                self._cancel_handler = None
                self._handler_token = None

    def request_local_cancel(self):
        self._cancelled.set()

    def _read_cancel_flag(self):
        if self.redis is None:
            return False
        try:
            return bool(self.redis.get(self.key))
        except Exception:
            self.redis = None
            return False

    def _invoke_cancel_handler(self):
        if time.monotonic() - self._last_cancel_attempt < 0.4:
            return
        self._last_cancel_attempt = time.monotonic()
        with self._handler_lock:
            handler = self._cancel_handler
            if not handler:
                return
            try:
                handler()
            except Exception:
                logger.debug('SQL停止信号未能中断当前数据库调用', exc_info=True)

    def _watch(self):
        next_redis_attempt = 0.0
        while not self._stop.wait(self.poll_interval):
            if not self.cancel_requested and self.redis is None and time.monotonic() >= next_redis_attempt:
                try:
                    self.redis = get_redis(required=True)
                except Exception:
                    next_redis_attempt = time.monotonic() + 1
            if not self.cancel_requested and self._read_cancel_flag():
                self._cancelled.set()
            if self.cancel_requested:
                self._invoke_cancel_handler()


def request_query_cancellation(username, query_id, redis_client=None):
    query_id = _validate_query_id(query_id)
    key = query_cancel_key(username, query_id)
    with _ACTIVE_LOCK:
        active = _ACTIVE_QUERIES.get((str(username or ''), query_id))
    if active:
        active.request_local_cancel()
    client = redis_client
    try:
        if client is None:
            client = get_redis(required=True)
        client.set(key, '1', ex=_CANCEL_TTL)
    except Exception as exc:
        if active:
            return True
        raise QueryCancellationUnavailable('无法发送停止信号，SQL 仍在执行') from exc
    return True

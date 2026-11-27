"""Bounded application logs shared by local, Gunicorn and worker processes."""

import fcntl
import logging
import os
from pathlib import Path
import re
import time

MAX_BYTES = 10 * 1024 * 1024
BACKUPS = 3
TAIL_BYTES = 256 * 1024
FORMAT = '%(asctime)s [%(levelname)s] %(name)s: %(message)s'
_SECRET = re.compile(r'(?i)(\b(?:[a-z0-9]+[_-])*(?:password|passwd|api[_-]?key|token|authorization|cookie|secret|aes[_-]?key)\b[\s\"\x27]*[:=]\s*)(?:Bearer\s+)?(?:\"[^\"]*\"|\x27[^\x27]*\x27|[^\s,;}]+)')
_WORKFLOW_DEBUG_RUN_STATUS_PATH = re.compile(r'^/myai/apijson/manager/workflows/\d+/runs/[^/]+$')


def _shanghai_converter(timestamp):
    return time.gmtime(timestamp + 8 * 60 * 60)


def log_directory():
    return Path(os.getenv('MYAI_LOG_DIR') or Path(os.getenv('MYAI_STATE_DIR') or Path(__file__).resolve().parent.parent / '.myai-state') / 'logs')


def redact(text):
    return _SECRET.sub(r'\1[REDACTED_SECRET]', text)


class ApplicationLogHandler(logging.Handler):
    def __init__(self, directory=None, max_bytes=MAX_BYTES):
        super().__init__()
        self.directory = Path(directory) if directory is not None else log_directory()
        self.max_bytes = max_bytes
        formatter = logging.Formatter(FORMAT)
        formatter.converter = _shanghai_converter
        self.setFormatter(formatter)

    def emit(self, record):
        try:
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            message = redact(self.format(record)).encode('utf-8', errors='replace')
            # Bound a single oversized record too, while retaining its tail.
            message = message[-self.max_bytes + 1:].decode('utf-8', errors='ignore').encode('utf-8') + b'\n'
            with open(self.directory / '.lock', 'a', encoding='utf-8') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                path = self.directory / 'application.log'
                if path.exists() and path.stat().st_size + len(message) > self.max_bytes:
                    for index in range(BACKUPS, 0, -1):
                        source = path if index == 1 else self.directory / f'application.log.{index - 1}'
                        if source.exists():
                            source.replace(self.directory / f'application.log.{index}')
                # Reopen under the process lock: no worker retains a rotated inode.
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
                with os.fdopen(fd, 'ab') as stream:
                    stream.write(message)
        except OSError:
            # File logging failure must not interrupt requests or console logging.
            self.handleError(record)


class RuntimeLogAccessFilter(logging.Filter):
    """Exclude only the log snapshot endpoint from server access logs."""
    def filter(self, record):
        args = record.args
        if isinstance(args, tuple) and len(args) == 5:
            # Uvicorn: client, method, path with query, HTTP version, status.
            path = args[2]
        elif isinstance(args, dict):
            # Gunicorn access log atoms.
            path = args.get('U', '')
        else:
            return True
        return str(path).split('?', 1)[0].rstrip('/') != '/myai/apijson/manager/runtime-logs'


def configure_application_logging():
    root = logging.getLogger()
    handler = next((item for item in root.handlers if isinstance(item, ApplicationLogHandler)), None)
    if handler is None:
        handler = ApplicationLogHandler()
        root.addHandler(handler)
    for name in ('gunicorn.error', 'uvicorn'):
        target = logging.getLogger(name)
        if not target.propagate and handler not in target.handlers:
            target.addHandler(handler)
    for name in ('uvicorn.access', 'gunicorn.access'):
        target = logging.getLogger(name)
        if not any(isinstance(item, RuntimeLogAccessFilter) for item in target.filters):
            target.addFilter(RuntimeLogAccessFilter())
    return handler


def read_application_logs():
    """Read only a bounded suffix, including the previous file across rotation."""
    directory = log_directory()
    if not directory.exists():
        return {'text': '', 'truncated': False}
    chunks = []
    remaining = TAIL_BYTES
    truncated = False
    with open(directory / '.lock', 'a', encoding='utf-8') as lock:
        fcntl.flock(lock, fcntl.LOCK_SH)
        for index in range(BACKUPS + 1):
            path = directory / ('application.log' if index == 0 else f'application.log.{index}')
            if not path.exists():
                continue
            with open(path, 'rb') as stream:
                size = os.fstat(stream.fileno()).st_size
                count = min(size, remaining)
                stream.seek(size - count)
                chunk = stream.read(count)
            chunks.insert(0, chunk)
            remaining -= count
            if size > count:
                truncated = True
                break
    raw = b''.join(chunks)
    if truncated:
        raw = raw.partition(b'\n')[2]
    lines = raw.decode('utf-8', errors='replace').splitlines()
    return {'text': redact('\n'.join(lines[-1000:])), 'truncated': truncated or len(lines) > 1000}


class RequestLogMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or scope['path'].startswith('/myai/manager/assets/') or scope['path'].rstrip('/') == '/myai/apijson/manager/runtime-logs':
            return await self.app(scope, receive, send)
        suppress_success_log = (
            scope['method'] == 'POST'
            and _WORKFLOW_DEBUG_RUN_STATUS_PATH.fullmatch(scope['path']) is not None
        )
        started = time.monotonic()
        status = 500

        async def capture(message):
            nonlocal status
            if message['type'] == 'http.response.start':
                status = message['status']
            await send(message)

        try:
            await self.app(scope, receive, capture)
        finally:
            if not (suppress_success_log and 200 <= status < 300):
                logging.getLogger('myai.requests').info('%s %s %s %.1fms', scope['method'], scope['path'], status, (time.monotonic() - started) * 1000)

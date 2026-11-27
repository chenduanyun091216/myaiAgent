"""Persist call metadata in MySQL without retaining prompts or responses."""

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date
import logging
import time
import uuid

from models.llm.usage_repository import UsageRepository, AsyncUsageRepository

logger = logging.getLogger(__name__)
_namecode = ContextVar('llm_usage_namecode', default=None)


def _clean_namecode(namecode):
    value = str(namecode or '').strip()
    return value[:64] or None


@contextmanager
def llm_usage_context(namecode=None):
    token = _namecode.set(_clean_namecode(namecode))
    try:
        yield
    finally:
        _namecode.reset(token)


def current_namecode():
    return _namecode.get()


def usage_tokens(response_data):
    usage = (response_data or {}).get('usage') or {}
    input_tokens = usage.get('prompt_tokens', usage.get('input_tokens', 0)) or 0
    output_tokens = usage.get('completion_tokens', usage.get('output_tokens', 0)) or 0
    total_tokens = usage.get('total_tokens', 0) or 0
    try:
        input_tokens, output_tokens, total_tokens = map(int, (input_tokens, output_tokens, total_tokens))
    except (TypeError, ValueError):
        return 0, 0, 0
    return max(0, input_tokens), max(0, output_tokens), max(0, total_tokens or input_tokens + output_tokens)


def _usage_event(model, response_data, success, namecode):
    input_tokens, output_tokens, total_tokens = usage_tokens(response_data)
    return {
        'event_id': uuid.uuid4().hex, 'model': str(model or '')[:128],
        'namecode': _clean_namecode(namecode) if namecode is not None else current_namecode(),
        'request_date': date.today().isoformat(), 'created_at': time.time(),
        'input_tokens': input_tokens, 'output_tokens': output_tokens,
        'total_tokens': total_tokens, 'success': int(bool(success)),
    }


def record_llm_usage(model, response_data=None, success=False, namecode=None):
    event = _usage_event(model, response_data, success, namecode)
    try:
        UsageRepository().record(event)
        return True
    except Exception:
        # Usage remains operational telemetry, not a billing commitment. Never log data/SQL.
        logger.error('LLM 用量持久化失败（不影响原调用）')
        return False


def schedule_llm_usage(model, response_data=None, success=False, namecode=None):
    # Commit before returning instead of relying on an unjoined daemon thread.
    return record_llm_usage(model, response_data, success, namecode)


async def arecord_llm_usage(model, response_data=None, success=False, namecode=None):
    event = _usage_event(model, response_data, success, namecode)
    try:
        await AsyncUsageRepository().record(event)
        return True
    except Exception:
        logger.error('LLM 用量持久化失败（不影响原调用）')
        return False


class LLMUsageService:
    def __init__(self, repository=None):
        self.repository = repository

    def dashboard(self, days=14):
        days = max(1, min(int(days), 90))
        return (self.repository or UsageRepository()).dashboard(days)

    async def adashboard(self, days=14):
        days = max(1, min(int(days), 90))
        return await (self.repository or AsyncUsageRepository()).dashboard(days)

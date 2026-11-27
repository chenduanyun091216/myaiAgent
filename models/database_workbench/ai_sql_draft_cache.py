"""Bounded exact-request draft cache; generated drafts are never training examples."""
import hashlib
import json
import time

from redis.exceptions import RedisError

from config import config
from models.database_workbench.ai_sql_index import AiSqlSchemaIndex, _CACHE_DETAIL


class AiSqlDraftCache:
    def __init__(self, redis_provider, clock=None):
        self.redis_provider = redis_provider
        self.clock = clock or time.time

    @staticmethod
    def _key(database, version, question, context_table):
        identity = json.dumps([
            'vanna-mschema-draft-first-2', version, question, context_table,
            config.LLM_BASE_URL, config.LLM_MODEL,
        ], ensure_ascii=False)
        digest = hashlib.sha256(identity.encode()).hexdigest()
        prefix = AiSqlSchemaIndex._prefix(database) + ':drafts'
        return prefix + ':' + digest, prefix + ':recent'

    def get(self, database, version, question, context_table):
        key, _recent = self._key(database, version, question, context_table)
        try:
            raw = self.redis_provider().get(key)
            value = json.loads(raw) if raw else None
            return value if isinstance(value, str) and value.strip() and len(value) <= 16000 else None
        except (RedisError, RuntimeError, ValueError, TypeError):
            return None

    def put(self, database, version, question, context_table, sql):
        if len(sql) > 16000:
            return
        key, recent = self._key(database, version, question, context_table)
        try:
            self.redis_provider().eval(_CACHE_DETAIL, 2, key, recent, json.dumps(sql, ensure_ascii=False), 300, self.clock(), 64)
        except (RedisError, RuntimeError):
            pass

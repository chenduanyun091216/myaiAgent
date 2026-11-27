"""Real SQLite transactions with deterministic Redis fixtures; no external writes."""

import fnmatch
from contextlib import contextmanager
from functools import wraps
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from models.storage.database import BusinessDatabase


class MemoryRedis:
    def __init__(self, values=None):
        self.values = values or {}

    def get(self, key):
        return self.values.get(key)

    def setex(self, key, _ttl, value):
        self.values[key] = value
        return True

    def delete(self, *keys):
        return sum(self.values.pop(key, None) is not None for key in keys)

    def hgetall(self, key):
        return dict(self.values.get(key, {}))

    def lrange(self, key, start, end):
        values = self.values.get(key, [])
        return values[start:] if end == -1 else values[start:end + 1]

    def zrange(self, key, start, end):
        return self.lrange(key, start, end)

    def scan(self, _cursor, match, count):
        return 0, [key for key in self.values if fnmatch.fnmatchcase(key, match)]


@contextmanager
def isolated_storage(values=None, database_path=None):
    redis = MemoryRedis(values)
    engine = create_engine('sqlite:///' + str(database_path), connect_args={'check_same_thread': False}) if database_path else create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread': False})
    database = BusinessDatabase(engine)
    database.init_tables()
    from models.manager import config as app_config
    from models.chat import intent
    old_app_cache = dict(app_config._cache)
    old_chat_cache = dict(intent._config_cache)
    app_config._cache.update(ts=0, value=None)
    intent._config_cache.update(ts=0, cfg=None)
    try:
        with patch('models.storage.database._database', database), \
                patch('client.redis_client._redis_instance', redis), \
                patch('models.chat.repository.get_redis', return_value=redis), \
                patch('models.manager.settings.get_redis', return_value=redis), \
                patch('models.manager.config.get_redis', return_value=redis):
            yield database, redis
    finally:
        app_config._cache.update(old_app_cache)
        intent._config_cache.update(old_chat_cache)
        engine.dispose()


def isolated_storage_test(function):
    @wraps(function)
    def wrapped():
        with isolated_storage():
            return function()
    return wrapped

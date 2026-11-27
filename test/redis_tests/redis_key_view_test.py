import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import views.redis_view as redis_view


class FakeRequest:
    def __init__(self, data):
        self._data = data

    async def json(self):
        return self._data


class FakeRedis:
    def __init__(self):
        self.store = {}

    def type(self, key):
        if key not in self.store:
            return "none"
        return self.store[key][0]

    def get(self, key):
        return self.store[key][1]

    def set(self, key, value):
        self.store[key] = ("string", value)
        return True

    def delete(self, key):
        self.store.pop(key, None)

    def lrange(self, key, start, end):
        return list(self.store[key][1])

    def rpush(self, key, *values):
        current = self.store.setdefault(key, ("list", []))[1]
        current.extend(values)
        return len(current)

    def smembers(self, key):
        return set(self.store[key][1])

    def sadd(self, key, *values):
        current = self.store.setdefault(key, ("set", set()))[1]
        before = len(current)
        current.update(values)
        return len(current) - before

    def hgetall(self, key):
        return dict(self.store[key][1])


def test_set_and_get_string_key():
    fake = FakeRedis()
    original_get_redis = redis_view.get_redis
    redis_view.get_redis = lambda: fake
    try:
        set_response = asyncio.run(redis_view.set_key(FakeRequest({
            "key": "scene:stopwords",
            "type": "string",
            "value": ["的", "台区"],
        })))
        get_response = asyncio.run(redis_view.get_key(FakeRequest({
            "key": "scene:stopwords",
        })))
    finally:
        redis_view.get_redis = original_get_redis

    assert set_response["type"] == "string"
    assert get_response["exists"] is True
    assert get_response["value"] == '["的", "台区"]'


def test_append_set_key_deduplicates_values():
    fake = FakeRedis()
    original_get_redis = redis_view.get_redis
    redis_view.get_redis = lambda: fake
    try:
        asyncio.run(redis_view.set_key(FakeRequest({
            "key": "scene:stopwords",
            "type": "set",
            "value": ["的", "台区"],
        })))
        response = asyncio.run(redis_view.set_key(FakeRequest({
            "key": "scene:stopwords",
            "type": "set",
            "mode": "append",
            "value": ["台区", "用户"],
        })))
    finally:
        redis_view.get_redis = original_get_redis

    assert response["type"] == "set"
    assert response["value"] == ["台区", "用户", "的"]


if __name__ == "__main__":
    test_set_and_get_string_key()
    test_append_set_key_deduplicates_values()

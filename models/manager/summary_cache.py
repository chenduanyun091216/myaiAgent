"""Short-lived shared cache for non-authoritative Manager aggregates only."""

import json
import uuid
from datetime import date

from redis.exceptions import LockError
from fastapi.encoders import jsonable_encoder

from client.redis_client import get_redis, get_async_redis
from utils.async_boundary import call_service, await_complete

_PREFIX = 'myai:manager:summary:v1:'
_REVISION_KEY = _PREFIX + 'revision'


def invalidate_summaries():
    try:
        # Longer than every aggregate TTL; in-flight old writes keep their old key.
        get_redis().set(_REVISION_KEY, uuid.uuid4().hex, ex=120)
    except Exception:
        pass  # Cached aggregates still expire; mutations must not depend on Redis.


def cached_summary(name, ttl, loader):
    try:
        redis = get_redis()
        revision = redis.get(_REVISION_KEY) or 'initial'
        key = f'{_PREFIX}{date.today().isoformat()}:{revision}:{name}'
        cached = redis.get(key)
        if cached is not None:
            return json.loads(cached)
        lock = redis.lock(key + ':lock', timeout=15, blocking_timeout=0.3)
        lock.__enter__()
    except Exception:
        return loader()
    try:
        try:
            cached = redis.get(key)
            if cached is not None:
                return json.loads(cached)
        except Exception:
            pass
        value = loader()  # Query failures must propagate and must never be cached.
        try:
            redis.setex(key, ttl, json.dumps(jsonable_encoder(value), ensure_ascii=False))
        except Exception:
            pass
        return value
    finally:
        try:
            lock.__exit__(None, None, None)
        except LockError:
            pass
        except Exception:
            pass


async def ainvalidate_summaries():
    try:
        redis = await get_async_redis()
        await redis.set(_REVISION_KEY, uuid.uuid4().hex, ex=120)
    except Exception:
        pass


async def acached_summary(name, ttl, loader):
    async def load():
        return await call_service(loader)

    try:
        redis = await get_async_redis()
        revision = await redis.get(_REVISION_KEY) or 'initial'
        key = f'{_PREFIX}{date.today().isoformat()}:{revision}:{name}'
        cached = await redis.get(key)
        if cached is not None:
            return json.loads(cached)
        lock = redis.lock(key + ':lock', timeout=15, blocking_timeout=0.3, thread_local=False)
        await lock.__aenter__()
    except Exception:
        return await load()
    try:
        try:
            cached = await redis.get(key)
            if cached is not None:
                return json.loads(cached)
        except Exception:
            pass
        value = await load()
        try:
            await redis.setex(key, ttl, json.dumps(jsonable_encoder(value), ensure_ascii=False))
        except Exception:
            pass
        return value
    finally:
        try:
            await await_complete(lock.__aexit__(None, None, None))
        except Exception:
            pass

import logging
import threading
import time

import redis
from redis.backoff import NoBackoff
from redis.retry import Retry

from config import config

logger = logging.getLogger(__name__)

_redis_instance = None
_redis_failure_until = 0.0
_redis_lock = threading.Lock()


class _UnavailableRedis:
    def __getattr__(self, _name):
        raise redis.ConnectionError("Redis is temporarily unavailable")


_unavailable_redis = _UnavailableRedis()


def get_redis(required=False) -> redis.Redis:
    if _redis_instance is not None:
        return _redis_instance
    with _redis_lock:
        return _connect_redis(required)


def _connect_redis(required):
    global _redis_instance
    global _redis_failure_until
    if _redis_instance is not None:
        return _redis_instance
    if time.monotonic() < _redis_failure_until:
        if required:
            raise RuntimeError(f"Redis connect fail: {config.REDIS_HOST}:{config.REDIS_PORT}")
        return _unavailable_redis
    pool = redis.BlockingConnectionPool(
        max_connections=4,
        timeout=config.REDIS_CONNECT_TIMEOUT,
        host=config.REDIS_HOST,
        port=config.REDIS_PORT,
        password=config.REDIS_PASSWORD or None,
        db=config.REDIS_DB,
        decode_responses=True,
        socket_connect_timeout=config.REDIS_CONNECT_TIMEOUT,
        socket_timeout=config.REDIS_SOCKET_TIMEOUT,
        health_check_interval=config.REDIS_HEALTH_CHECK_INTERVAL,
        retry=Retry(NoBackoff(), 0),
    )
    r = redis.Redis.from_pool(pool)
    try:
        r.ping()
        logger.info("Redis connect ok: %s:%s", config.REDIS_HOST, config.REDIS_PORT)
        _redis_instance = r
    except redis.RedisError as e:
        try:
            r.close()
        except redis.RedisError:
            logger.warning("Redis connection cleanup failed")
        _redis_failure_until = time.monotonic() + config.REDIS_FAILURE_COOLDOWN
        logger.warning("Redis connect fail: %s:%s", config.REDIS_HOST, config.REDIS_PORT)
        if required:
            raise RuntimeError(
                f"Redis connect fail: {config.REDIS_HOST}:{config.REDIS_PORT}"
            ) from e
        return _unavailable_redis
    return r


async def get_async_redis(required=False):
    from redis import asyncio as async_redis
    from redis.asyncio.retry import Retry as AsyncRetry
    from client.async_resources import current_resources
    from utils.async_boundary import await_complete

    resources = current_resources()
    if resources is None:
        raise RuntimeError('Async Redis requires an application/execution resource scope')
    resources.check_owner()
    async with resources.redis_lock:
        if resources.redis is not None:
            return resources.redis
        if time.monotonic() < resources.redis_failure_until:
            if required:
                raise RuntimeError('Redis connect fail')
            return _unavailable_redis
        client = async_redis.Redis(
            host=config.REDIS_HOST, port=config.REDIS_PORT,
            password=config.REDIS_PASSWORD or None, db=config.REDIS_DB,
            decode_responses=True, max_connections=4,
            socket_connect_timeout=config.REDIS_CONNECT_TIMEOUT,
            socket_timeout=config.REDIS_SOCKET_TIMEOUT,
            health_check_interval=config.REDIS_HEALTH_CHECK_INTERVAL,
            retry=AsyncRetry(NoBackoff(), 0),
        )
        try:
            await client.ping()
        except BaseException as exc:
            try:
                await await_complete(client.aclose())
            except Exception as close_error:
                logger.warning('Redis cleanup failed: %s', type(close_error).__name__)
            if not isinstance(exc, redis.RedisError):
                raise
            resources.redis_failure_until = time.monotonic() + config.REDIS_FAILURE_COOLDOWN
            if required:
                raise RuntimeError('Redis connect fail') from exc
            return _unavailable_redis
        resources.redis = client
        return client

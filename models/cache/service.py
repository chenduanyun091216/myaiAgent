import json
import hashlib
import heapq
import logging
from datetime import datetime

from client.redis_client import get_redis, get_async_redis
from config import config

logger = logging.getLogger(__name__)

_CACHE_PREFIX = config.CACHE_PREFIX
_CACHE_TTL_SECONDS = 7 * 24 * 3600


class CacheService:
    """LLM 请求缓存服务，使用 Redis 存储，7 天自动过期"""

    def __init__(self):
        self._redis = None

    @property
    def redis(self):
        if self._redis is None:
            self._redis = get_redis()
        return self._redis

    @redis.setter
    def redis(self, value):
        self._redis = value

    async def aget_cache(self, request_hash):
        try:
            client = await get_async_redis()
            data = await client.get(f'{_CACHE_PREFIX}{request_hash}')
            if data:
                cached = json.loads(data)
                cached['from_cache'] = True
                return cached
        except Exception:
            logger.warning('查询异步缓存失败')
        return None

    async def asave_cache(self, request_hash, api_endpoint, request_params, response_data):
        try:
            value = json.dumps({
                'request_hash': request_hash, 'api_endpoint': api_endpoint,
                'request_params': request_params, 'response_data': response_data,
                'cached_at': datetime.now().isoformat(),
            }, ensure_ascii=False)
            client = await get_async_redis()
            await client.setex(f'{_CACHE_PREFIX}{request_hash}', _CACHE_TTL_SECONDS, value)
            return True
        except Exception:
            logger.warning('保存异步缓存失败')
            return False

    @staticmethod
    def compute_hash(endpoint: str, payload: dict) -> str:
        raw = json.dumps({"endpoint": endpoint, "payload": payload}, sort_keys=True, ensure_ascii=False)
        return hashlib.md5(raw.encode('utf-8')).hexdigest()

    def get_cache(self, request_hash: str):
        key = f"{_CACHE_PREFIX}{request_hash}"
        try:
            data = self.redis.get(key)
            if data:
                logger.debug("缓存命中")
                cached = json.loads(data)
                cached['from_cache'] = True
                return cached
            return None
        except Exception as e:
            logger.error("查询缓存失败: %s", e)
            return None

    def save_cache(self, request_hash: str, api_endpoint: str,
                   request_params: dict, response_data: dict) -> bool:
        key = f"{_CACHE_PREFIX}{request_hash}"
        try:
            value = json.dumps({
                "request_hash": request_hash,
                "api_endpoint": api_endpoint,
                "request_params": request_params,
                "response_data": response_data,
                "cached_at": datetime.now().isoformat(),
            }, ensure_ascii=False)
            self.redis.setex(key, _CACHE_TTL_SECONDS, value)
            logger.debug("缓存已保存")
            return True
        except Exception as e:
            logger.error("保存缓存失败: %s", e)
            return False

    def delete_cache(self, request_hash: str) -> bool:
        key = f"{_CACHE_PREFIX}{request_hash}"
        try:
            deleted = self.redis.delete(key)
            if deleted:
                logger.debug("缓存已删除")
            return deleted > 0
        except Exception as e:
            logger.error("删除缓存失败: %s", e)
            return False

    def clear_all_cache(self) -> int:
        count = 0
        cursor = 0
        try:
            while True:
                cursor, keys = self.redis.scan(cursor, match=f"{_CACHE_PREFIX}*", count=config.CACHE_SCAN_COUNT)
                if keys:
                    self.redis.delete(*keys)
                    count += len(keys)
                if cursor == 0:
                    break
            logger.debug("已清空所有缓存，共删除 %d 条", count)
            return count
        except Exception as e:
            logger.error("清空缓存失败: %s", e)
            return 0

    def list_cache(self, page: int, page_size: int) -> tuple:
        cursor = 0
        limit = page * page_size
        records = []
        total = 0
        while True:
            try:
                cursor, batch = self.redis.scan(cursor, match=f"{_CACHE_PREFIX}*", count=config.CACHE_SCAN_COUNT)
                if batch:
                    pipe = self.redis.pipeline()
                    for key in batch:
                        pipe.get(key)
                    values = pipe.execute()
                else:
                    values = []
            except Exception as e:
                logger.error("列出缓存失败: %s", e)
                return [], 0
            for raw in values:
                if raw is None:
                    continue
                try:
                    record = json.loads(raw)
                except (json.JSONDecodeError, TypeError):
                    continue
                rank = (record.get('cached_at', ''), -total)
                total += 1
                if len(records) < limit:
                    heapq.heappush(records, (rank, record))
                elif records and rank > records[0][0]:
                    heapq.heapreplace(records, (rank, record))
            if cursor == 0:
                break
        records.sort(key=lambda item: item[0], reverse=True)
        return [record for _, record in records[(page - 1) * page_size:]], total


    async def adelete_cache(self, request_hash: str) -> bool:
        key = f'{_CACHE_PREFIX}{request_hash}'
        try:
            redis = await get_async_redis()
            deleted = await redis.delete(key)
            if deleted:
                logger.debug('缓存已删除')
            return deleted > 0
        except Exception as e:
            logger.error('删除缓存失败: %s', e)
            return False

    async def aclear_all_cache(self) -> int:
        count = 0
        cursor = 0
        try:
            redis = await get_async_redis()
            while True:
                cursor, keys = await redis.scan(cursor, match=f'{_CACHE_PREFIX}*', count=config.CACHE_SCAN_COUNT)
                if keys:
                    await redis.delete(*keys)
                    count += len(keys)
                if cursor == 0:
                    break
            logger.debug('已清空所有缓存，共删除 %d 条', count)
            return count
        except Exception as e:
            logger.error('清空缓存失败: %s', e)
            return 0

    async def alist_cache(self, page: int, page_size: int) -> tuple:
        cursor = 0
        limit = page * page_size
        records = []
        total = 0
        while True:
            try:
                redis = await get_async_redis()
                cursor, batch = await redis.scan(cursor, match=f'{_CACHE_PREFIX}*', count=config.CACHE_SCAN_COUNT)
                if batch:
                    pipe = redis.pipeline()
                    for key in batch:
                        pipe.get(key)
                    values = await pipe.execute()
                else:
                    values = []
            except Exception as e:
                logger.error('列出缓存失败: %s', e)
                return ([], 0)
            for raw in values:
                if raw is None:
                    continue
                try:
                    record = json.loads(raw)
                except (json.JSONDecodeError, TypeError):
                    continue
                rank = (record.get('cached_at', ''), -total)
                total += 1
                if len(records) < limit:
                    heapq.heappush(records, (rank, record))
                elif records and rank > records[0][0]:
                    heapq.heapreplace(records, (rank, record))
            if cursor == 0:
                break
        records.sort(key=lambda item: item[0], reverse=True)
        return ([record for _, record in records[(page - 1) * page_size:]], total)

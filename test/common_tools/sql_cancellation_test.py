import threading
import time
import unittest
from unittest.mock import patch

from common_tools.query_cancellation import (
    QueryCancellationUnavailable,
    SqlQueryCancellation,
    query_cancel_key,
    request_query_cancellation,
)


class MemoryRedis:
    def __init__(self):
        self.values = {}
        self.lock = threading.Lock()

    def set(self, key, value, ex=None):
        with self.lock:
            self.values[key] = value
        return True

    def get(self, key):
        with self.lock:
            return self.values.get(key)

    def delete(self, key):
        with self.lock:
            self.values.pop(key, None)


class SqlCancellationTest(unittest.TestCase):
    def test_cancel_request_is_scoped_to_user_and_execution_id(self):
        redis = MemoryRedis()
        query_id = 'a' * 32
        self.assertNotEqual(query_cancel_key('alice', query_id), query_cancel_key('bob', query_id))
        self.assertTrue(request_query_cancellation('alice', query_id, redis_client=redis))
        self.assertEqual(redis.get(query_cancel_key('alice', query_id)), '1')

    def test_local_cancel_wakes_the_running_query_handler(self):
        redis = MemoryRedis()
        query_id = 'b' * 32
        cancelled = threading.Event()
        with SqlQueryCancellation('alice', query_id, redis_client=redis, poll_interval=0.01) as query:
            query.attach(cancelled.set)
            self.assertTrue(request_query_cancellation('alice', query_id, redis_client=redis))
            self.assertTrue(cancelled.wait(1))
            self.assertTrue(query.cancel_requested)

    def test_redis_cancel_flag_reaches_a_different_worker_context(self):
        redis = MemoryRedis()
        query_id = 'c' * 32
        cancelled = threading.Event()
        with SqlQueryCancellation('alice', query_id, redis_client=redis, poll_interval=0.01) as query:
            query.attach(cancelled.set)
            redis.set(query_cancel_key('alice', query_id), '1', ex=60)
            self.assertTrue(cancelled.wait(1))
            self.assertTrue(query.cancel_requested)

    def test_preexisting_redis_cancel_flag_blocks_query_start(self):
        redis = MemoryRedis()
        query_id = 'e' * 32
        redis.set(query_cancel_key('alice', query_id), '1', ex=60)
        with SqlQueryCancellation('alice', query_id, redis_client=redis) as query:
            with self.assertRaisesRegex(RuntimeError, 'SQL 已停止'):
                query.check()

    def test_invalid_ids_and_unavailable_cross_worker_signal_fail_closed(self):
        redis = MemoryRedis()
        with self.assertRaises(ValueError):
            request_query_cancellation('alice', '../not-an-id', redis_client=redis)
        with patch('common_tools.query_cancellation.get_redis', side_effect=RuntimeError('redis unavailable')):
            with self.assertRaises(QueryCancellationUnavailable):
                request_query_cancellation('alice', 'd' * 32)


if __name__ == '__main__':
    unittest.main()

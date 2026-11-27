import unittest
from unittest.mock import patch

from models.manager.summary_cache import cached_summary, invalidate_summaries


class FakeRedis:
    def __init__(self):
        self.values = {}

    def get(self, key):
        return self.values.get(key)

    def set(self, key, value, **kwargs):
        self.values[key] = value
        return True

    def setex(self, key, ttl, value):
        self.values[key] = value

    def lock(self, *args, **kwargs):
        from contextlib import nullcontext
        return nullcontext()


class SummaryCacheTest(unittest.TestCase):
    def test_hit_and_cross_request_invalidation(self):
        redis = FakeRedis()
        with patch('models.manager.summary_cache.get_redis', return_value=redis):
            loader = unittest.mock.Mock(return_value={'total': 2})
            self.assertEqual(cached_summary('test', 15, loader), {'total': 2})
            self.assertEqual(cached_summary('test', 15, loader), {'total': 2})
            self.assertEqual(loader.call_count, 1)
            invalidate_summaries()
            cached_summary('test', 15, loader)
            self.assertEqual(loader.call_count, 2)

    def test_cache_failure_falls_back_but_loader_failure_is_not_retried(self):
        with patch('models.manager.summary_cache.get_redis', side_effect=RuntimeError('offline')):
            self.assertEqual(cached_summary('test', 15, lambda: {'total': 1}), {'total': 1})
        with patch('models.manager.summary_cache.get_redis', return_value=FakeRedis()):
            loader = unittest.mock.Mock(side_effect=ValueError('query failed'))
            with self.assertRaisesRegex(ValueError, 'query failed'):
                cached_summary('test', 15, loader)
            self.assertEqual(loader.call_count, 1)

    def test_mysql_decimal_aggregates_are_cached_as_json_numbers(self):
        from decimal import Decimal
        redis = FakeRedis()
        with patch('models.manager.summary_cache.get_redis', return_value=redis):
            loader = unittest.mock.Mock(return_value={'calls': Decimal('7')})
            cached_summary('decimal', 10, loader)
            result = cached_summary('decimal', 10, loader)
            self.assertEqual(result['calls'], 7)
            self.assertIsInstance(result['calls'], (int, float))
            loader.assert_called_once()

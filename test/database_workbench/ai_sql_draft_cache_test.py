import unittest

from models.database_workbench.ai_sql_draft_cache import AiSqlDraftCache
from test.database_workbench.ai_sql_index_test import FakeRedis, FakeClock


class AiSqlDraftCacheTest(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.redis = FakeRedis()
        self.redis.clock = self.clock
        self.cache = AiSqlDraftCache(lambda: self.redis, clock=self.clock)

    def test_exact_question_version_and_context_are_isolated(self):
        self.cache.put('mysql', 'v1', '查询男员工', 'staff', 'SELECT 1')
        self.assertEqual(self.cache.get('mysql', 'v1', '查询男员工', 'staff'), 'SELECT 1')
        self.assertIsNone(self.cache.get('mysql', 'v2', '查询男员工', 'staff'))
        self.assertIsNone(self.cache.get('mysql', 'v1', '查询女员工', 'staff'))
        self.assertIsNone(self.cache.get('mysql', 'v1', '查询男员工', 'other'))
        self.clock.value += 301
        self.assertIsNone(self.cache.get('mysql', 'v1', '查询男员工', 'staff'))

    def test_optional_cache_failure_never_breaks_generation(self):
        cache = AiSqlDraftCache(lambda: (_ for _ in ()).throw(RuntimeError('unavailable')))
        self.assertIsNone(cache.get('mysql', 'v1', '问题', None))
        cache.put('mysql', 'v1', '问题', None, 'SELECT 1')

    def test_entry_count_is_bounded(self):
        for index in range(70):
            self.clock.value += 1
            self.cache.put('mysql', 'v1', str(index), None, 'SELECT 1')
        self.assertIsNone(self.cache.get('mysql', 'v1', '0', None))
        self.assertEqual(self.cache.get('mysql', 'v1', '69', None), 'SELECT 1')


if __name__ == '__main__':
    unittest.main()

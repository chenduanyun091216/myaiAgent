"""List pagination retains its contract without fetching every value at once."""

import json

from models.cache.service import CacheService


class _Redis:
    def __init__(self, values, batch_size=3):
        self.values = values
        self.keys = list(values)
        self.batch_size = batch_size
        self.max_pending = 0

    def scan(self, cursor, match, count):
        start = int(cursor)
        batch = self.keys[start:start + self.batch_size]
        end = start + len(batch)
        return (end if end < len(self.keys) else 0), batch

    def pipeline(self):
        redis = self

        class _Pipeline:
            def __init__(self):
                self.keys = []

            def get(self, key):
                self.keys.append(key)

            def execute(self):
                redis.max_pending = max(redis.max_pending, len(self.keys))
                return [redis.values[key] for key in self.keys]

        return _Pipeline()


def test_list_cache_keeps_total_order_and_stable_timestamp_ties():
    times = ['03', '04', '04', '02', '05', '01']
    values = {f'key-{i}': json.dumps({'request_hash': str(i), 'cached_at': f'2026-{timestamp}'})
              for i, timestamp in enumerate(times)}
    values['missing'] = None
    values['malformed'] = '{'
    fake = _Redis(values)
    service = CacheService.__new__(CacheService)
    service.redis = fake

    first, total = service.list_cache(1, 2)
    second, second_total = service.list_cache(2, 2)

    assert [item['request_hash'] for item in first] == ['4', '1']
    assert [item['request_hash'] for item in second] == ['2', '0']
    assert total == second_total == 6


def test_list_cache_only_pipelines_one_scan_batch():
    values = {f'key-{i}': json.dumps({'cached_at': f'{i:04d}'}) for i in range(21)}
    fake = _Redis(values)
    service = CacheService.__new__(CacheService)
    service.redis = fake

    records, total = service.list_cache(1, 2)

    assert len(records) == 2
    assert total == 21
    assert fake.max_pending <= fake.batch_size


def test_list_cache_retains_duplicate_scan_entries_and_empty_page():
    values = {'first': json.dumps({'request_hash': 'a', 'cached_at': '2026-01'}),
              'second': json.dumps({'request_hash': 'b', 'cached_at': '2026-02'})}
    fake = _Redis(values)
    fake.keys = ['first', 'second', 'first']
    service = CacheService.__new__(CacheService)
    service.redis = fake

    page, total = service.list_cache(2, 2)
    beyond, beyond_total = service.list_cache(3, 2)

    assert [item['request_hash'] for item in page] == ['a']
    assert beyond == []
    assert total == beyond_total == 3

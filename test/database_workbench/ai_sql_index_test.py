import json
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import redis

from models.database_workbench.ai_sql_index import (
    _BEGIN_REFRESH,
    _CACHE_DETAIL,
    AiSqlSchemaIndex,
    AiSqlIndexError,
    _INVALIDATE,
    _INVALIDATE_IF_VERSION,
    _PUBLISH,
    _RELEASE,
    _RENEW,
)


class FakeRedis:
    def __init__(self):
        self.values = {}
        self.expires = {}
        self.detail_entries = {}
        self.clock = time.time

    def get(self, key):
        if key in self.expires and self.clock() >= self.expires[key]:
            self.values.pop(key, None)
            self.expires.pop(key, None)
        return self.values.get(key)

    def set(self, key, value, nx=False, ex=None):
        if nx and self.get(key) is not None:
            return False
        self.values[key] = str(value)
        if ex:
            self.expires[key] = self.clock() + ex
        else:
            self.expires.pop(key, None)
        return True

    def setnx(self, key, value):
        return self.set(key, value, nx=True)

    def incr(self, key):
        value = int(self.values.get(key) or 0) + 1
        self.values[key] = str(value)
        return value

    def eval(self, script, key_count, *args):
        keys = args[:key_count]
        values = args[key_count:]
        if script == _CACHE_DETAIL:
            self.set(keys[0], values[0], ex=int(values[1]))
            entries = self.detail_entries.setdefault(keys[1], {})
            entries[keys[0]] = float(values[2])
            stale = sorted(entries, key=lambda key: (entries[key], key))[:-int(values[3])]
            for key in stale:
                entries.pop(key)
                self.values.pop(key, None)
            return 1
        if script == _INVALIDATE:
            epoch = self.incr(keys[0])
            self.values[keys[1]] = values[0]
            return epoch
        if script == _BEGIN_REFRESH:
            if keys[3] in self.values:
                return 0
            if not self.set(keys[0], values[0], nx=True, ex=int(values[2])):
                return -1
            state = json.loads(self.values.get(keys[1]) or '{}')
            state.update({
                'database': values[0], 'status': 'stale', 'error': values[1], 'fingerprint_checked_at': 0,
            })
            self.incr(keys[2])
            self.values[keys[1]] = json.dumps(state)
            return 1
        if script == _INVALIDATE_IF_VERSION:
            state = json.loads(self.values.get(keys[1]) or '{}')
            if state.get('status') != 'ready' or state.get('schema_fingerprint') != values[0]:
                return 0
            self.incr(keys[0])
            self.values[keys[1]] = values[1]
            return 1
        if script == _PUBLISH:
            if self.values.get(keys[0]) != values[0] or self.values.get(keys[1]) != values[1]:
                return 0
            self.values[keys[2]] = values[2]
            return 1
        if script == _RENEW:
            return int(self.values.get(keys[0]) == values[0])
        if script == _RELEASE:
            if self.values.get(keys[0]) == values[0]:
                del self.values[keys[0]]
                return 1
            return 0
        raise AssertionError('unexpected Redis script')


class FakeCollection:
    def __init__(self):
        self.documents = {}
        self.upserted = []
        self.before_upsert = None
        self.query_n_results = []
        self.query_fail_above = None

    def upsert(self, documents, ids, metadatas):
        if self.before_upsert:
            callback, self.before_upsert = self.before_upsert, None
            callback()
        self.upserted.extend(ids)
        for document, identifier, metadata in zip(documents, ids, metadatas):
            self.documents[identifier] = (document, metadata)

    def get(self, where=None, include=None):
        def matches(metadata):
            if where is None:
                return True
            clauses = where.get('$and') or [where]
            return all(
                metadata.get(key) == (value.get('$eq') if isinstance(value, dict) else value)
                for clause in clauses for key, value in clause.items()
            )
        values = [
            (identifier, document, metadata)
            for identifier, (document, metadata) in self.documents.items()
            if matches(metadata)
        ]
        return {
            'ids': [value[0] for value in values],
            'documents': [value[1] for value in values],
            'metadatas': [value[2] for value in values],
        }

    def query(self, query_texts, n_results, where, include):
        self.query_n_results.append(n_results)
        if self.query_fail_above is not None and n_results > self.query_fail_above:
            raise RuntimeError('Cannot return the results in a contigious 2D array. Probably ef or M is too small')
        connection = where['$and'][1]['connection_id']['$eq']
        versions = where['$and'][2]['document_version']['$in']
        values = [
            (identifier, document, metadata)
            for identifier, (document, metadata) in self.documents.items()
            if metadata.get('connection_id') == connection and metadata.get('document_version') in versions
        ][:n_results]
        return {
            'ids': [[value[0] for value in values]],
            'documents': [[value[1] for value in values]],
            'metadatas': [[value[2] for value in values]],
            'distances': [[0.1 for _ in values]],
        }

    def delete(self, ids):
        for identifier in ids:
            self.documents.pop(identifier, None)


class FakeClock:
    def __init__(self):
        self.value = 1000.0

    def __call__(self):
        return self.value


class AiSqlIndexTest(unittest.TestCase):
    def setUp(self):
        self.redis = FakeRedis()
        self.collection = FakeCollection()
        self.clock = FakeClock()
        self.redis.clock = self.clock
        self.schema_calls = []
        self.schema = {
            'database': 'mysql',
            'objects': [
                {
                    'name': 'orders', 'type': 'BASE TABLE', 'comment': '订单',
                    'columns': [{'name': 'amount', 'type': 'DECIMAL(10,2)', 'nullable': False, 'comment': '金额'}],
                    'unique_keys': [],
                    'foreign_keys': [{'name': 'fk_customer', 'columns': ['customer_id'], 'referenced_table': 'customers', 'referenced_columns': ['id']}],
                },
                {
                    'name': 'customers', 'type': 'TABLE', 'comment': '客户',
                    'columns': [{'name': 'id', 'type': 'INT', 'nullable': False, 'comment': ''}],
                    'unique_keys': [], 'foreign_keys': [],
                },
            ],
        }
        self.index = AiSqlSchemaIndex(
            self.load_schema,
            redis_client=self.redis,
            vector_provider=lambda _database: self.collection,
            clock=self.clock,
        )

    def load_schema(self, database, names=None):
        self.schema_calls.append(None if names is None else list(names))
        objects = self.schema['objects']
        if names is not None:
            requested = {name.casefold() for name in names}
            objects = [item for item in objects if item['name'].casefold() in requested]
        return {'database': database, 'objects': objects}

    def build(self):
        _state, token, epoch = self.index.claim_build('mysql')
        self.assertIsNotNone(token)
        self.index.build_claimed('mysql', token, epoch)

    def test_current_table_avoids_vector_query_and_explicit_table_overrides_it(self):
        self.build()
        with patch.object(self.index, '_vector', side_effect=AssertionError('no embedding required')):
            result = self.index.retrieve('mysql', '统计记录数量', context_table='orders')
            self.assertEqual(result['table_names'], ['orders'])
            result = self.index.retrieve('mysql', '查询 customers', context_table='orders')
            self.assertEqual(result['table_names'], ['customers'])
            result = self.index.retrieve('mysql', '查询customers的人数统计', context_table='orders')
            self.assertEqual(result['table_names'], ['customers'])
        result = self.index.retrieve('mysql', '关联客户查询', context_table='orders')
        self.assertEqual(set(result['table_names']), {'orders', 'customers'})

    def test_unknown_current_table_is_rejected(self):
        self.build()
        with self.assertRaises(AiSqlIndexError):
            self.index.retrieve('mysql', '统计数量', context_table='unknown_table')

    def test_index_build_publishes_versioned_schema_docs_and_rechecks_candidates(self):
        self.build()
        status = self.index.get_status('mysql', check_freshness=False)
        self.assertEqual(status['status'], 'ready')
        self.assertEqual(status['object_count'], 2)
        self.assertEqual(status['column_count'], 2)
        result = self.index.retrieve('mysql', '订单金额', top_k=1)
        self.assertEqual({item['name'] for item in result['schema']['objects']}, {'orders', 'customers'})
        self.assertEqual(result['index_version'], status['index_version'])
        self.assertTrue(all('amount' in text or '客户' in text for text, _ in self.collection.documents.values()))

    def test_hnsw_result_error_reduces_top_k_until_query_succeeds(self):
        self.schema['objects'] = [
            {'name': f'table_{index}', 'type': 'TABLE', 'columns': [], 'foreign_keys': [], 'unique_keys': []}
            for index in range(8)
        ]
        self.build()
        self.collection.query_fail_above = 2

        result = self.index.retrieve('mysql', '查询数据', top_k=6, neighbor_limit=0)

        self.assertEqual(self.collection.query_n_results, [6, 3, 1])
        self.assertLessEqual(len(result['table_names']), 1)
        self.assertIn('向量索引检索发生降级', result['warnings'][0])

    def test_hnsw_result_error_at_one_candidate_returns_index_error(self):
        self.build()
        self.collection.query_fail_above = 0

        with self.assertRaisesRegex(AiSqlIndexError, '向量索引检索失败'):
            self.index.retrieve('mysql', '订单金额', top_k=6, neighbor_limit=0)

        self.assertEqual(self.collection.query_n_results, [2, 1])

    def test_each_table_is_stored_as_one_document_with_all_columns(self):
        self.schema['objects'][0]['columns'] = [
            {'name': f'column_{index}', 'type': 'VARCHAR(20)', 'nullable': True, 'comment': ''}
            for index in range(70)
        ]
        self.collection.documents['legacy_orders_chunk'] = (
            '旧版分块文档', {'database': 'mysql', 'index_version': 'legacy', 'table_name': 'orders', 'chunk_number': 1},
        )
        self.build()
        documents = [
            (document, metadata)
            for document, metadata in self.collection.documents.values()
            if metadata['table_name'] == 'orders'
        ]
        self.assertEqual(len(documents), 1)
        document, metadata = documents[0]
        self.assertIn('字段 column_0 ', document)
        self.assertIn('字段 column_69 ', document)
        self.assertNotIn('chunk_number', metadata)
        self.assertEqual(self.index.get_status('mysql', check_freshness=False)['document_count'], 2)
        self.assertNotIn('legacy_orders_chunk', self.collection.documents)

    def test_external_schema_change_is_ignored_without_explicit_refresh(self):
        self.build()
        self.clock.value += 301
        self.schema['objects'][0]['columns'].append({'name': 'status', 'type': 'VARCHAR(10)', 'nullable': True, 'comment': ''})
        status = self.index.get_status('mysql')
        self.assertEqual(status['status'], 'ready')
        self.assertTrue(status['can_generate'])
        self.assertEqual(self.schema_calls, [None])

    def test_refresh_object_updates_only_target_vector_document(self):
        self.build()
        self.collection.upserted.clear()
        self.schema_calls.clear()
        self.schema['objects'][0]['columns'].append({'name': 'status', 'type': 'INT', 'nullable': True})

        self.assertTrue(self.index.refresh_object('mysql', 'orders'))

        self.assertEqual(self.schema_calls, [['orders']])
        self.assertEqual(len(self.collection.upserted), 1)
        state = json.loads(self.redis.get(self.index._keys('mysql')['state']))
        self.assertEqual(state['status'], 'ready')
        self.assertEqual(state['column_count'], 3)
        self.assertEqual(len(self.collection.documents), 2)

    def test_refresh_deleted_object_removes_only_its_vector_document(self):
        self.build()
        self.schema['objects'].pop(0)

        self.assertTrue(self.index.refresh_object('mysql', 'orders'))

        state = json.loads(self.redis.get(self.index._keys('mysql')['state']))
        self.assertEqual(set(state['table_manifest']), {'customers'})
        self.assertEqual(len(self.collection.documents), 1)

    def test_refresh_only_embeds_changed_documents_and_reuses_unchanged_versions(self):
        self.build()
        keys = self.index._keys('mysql')
        previous = json.loads(self.redis.get(keys['state']))['table_manifest']
        self.collection.upserted.clear()
        self.schema['objects'][0]['columns'].append({'name': 'status', 'type': 'INT', 'nullable': True})
        self.index.invalidate('mysql', 'changed orders')
        self.build()
        current = json.loads(self.redis.get(keys['state']))['table_manifest']
        self.assertEqual(len(self.collection.upserted), 1)
        self.assertEqual(current['customers'], previous['customers'])
        self.assertNotEqual(current['orders']['id'], previous['orders']['id'])
        self.assertEqual(len(self.collection.documents), 2)
        self.assertTrue(self.index.retrieve('mysql', '客户')['schema']['objects'])
        self.collection.upserted.clear()
        self.index.invalidate('mysql', 'manual refresh without schema changes')
        self.build()
        self.assertEqual(self.collection.upserted, [])

    def test_deleting_a_table_removes_its_document_without_embedding_unrelated_tables(self):
        self.schema['objects'][0]['foreign_keys'] = []
        self.build()
        self.collection.upserted.clear()
        self.schema['objects'].pop(0)
        self.index.invalidate('mysql')
        self.build()
        self.assertEqual(self.collection.upserted, [])
        self.assertEqual(len(self.collection.documents), 1)
        self.assertEqual(self.index.get_status('mysql', False)['document_count'], 1)

    def test_candidate_structure_cache_avoids_repeat_reads_and_expires_after_five_minutes(self):
        self.build()
        self.schema_calls.clear()
        self.index.retrieve('mysql', '订单')
        self.assertEqual(self.schema_calls, [['orders', 'customers']])
        self.schema_calls.clear()
        self.index.retrieve('mysql', '订单')
        self.assertEqual(self.schema_calls, [])
        cache_keys = [key for key in self.redis.values if ':detail:' in key]
        self.assertEqual(len(cache_keys), 2)
        self.assertTrue(all(self.redis.expires[key] == self.clock.value + 300 for key in cache_keys))
        self.clock.value += 301
        self.index.retrieve('mysql', '订单')
        self.assertEqual(self.schema_calls, [['orders', 'customers']])

    def test_candidate_schema_change_before_periodic_check_blocks_generation(self):
        self.build()
        self.schema['objects'][0]['columns'].append({'name': 'changed', 'type': 'INT'})
        with self.assertRaisesRegex(ValueError, '候选表结构已变化'):
            self.index.retrieve('mysql', '订单')
        self.assertEqual(self.index.get_status('mysql', False)['status'], 'stale')

    def test_legacy_ready_state_without_document_manifest_requests_migration(self):
        self.build()
        key = self.index._keys('mysql')['state']
        state = json.loads(self.redis.get(key))
        state.pop('table_manifest')
        self.redis.set(key, json.dumps(state))
        self.assertEqual(self.index.get_status('mysql')['status'], 'stale')

    def test_failed_rebuild_retains_manifest_for_incremental_retry(self):
        self.build()
        self.index.invalidate('mysql')
        _state, token, epoch = self.index.claim_build('mysql')
        original = self.index.schema_loader
        self.index.schema_loader = lambda _database: (_ for _ in ()).throw(ValueError('offline'))
        with self.assertLogs('models.database_workbench.ai_sql_index', level='ERROR'):
            self.index.build_claimed('mysql', token, epoch)
        self.assertTrue(json.loads(self.redis.get(self.index._keys('mysql')['state']))['table_manifest'])
        self.index.schema_loader = original
        self.collection.upserted.clear()
        self.build()
        self.assertEqual(self.collection.upserted, [])

    def test_expired_builder_documents_cannot_override_a_newer_published_index(self):
        self.build()
        self.index.invalidate('mysql')
        self.schema['objects'][0]['comment'] = 'older change'
        _state, token, epoch = self.index.claim_build('mysql')

        def newer_builder():
            self.clock.value += 301
            self.index.invalidate('mysql', 'newer change')
            self.schema['objects'][0]['comment'] = 'newer change'
            self.build()

        self.collection.before_upsert = newer_builder
        self.index.build_claimed('mysql', token, epoch)
        result = self.index.retrieve('mysql', '订单')
        order = next(item for item in result['schema']['objects'] if item['name'] == 'orders')
        self.assertEqual(order['comment'], 'newer change')
        self.assertEqual(self.index.get_status('mysql', False)['status'], 'ready')
        # A worker that resumes after losing its lease may leave an unreferenced document.
        # The next refresh removes it; active-version filters exclude it immediately.
        self.index.invalidate('mysql')
        self.build()
        self.assertEqual(len(self.collection.documents), 2)

    def test_connection_partitions_are_kept_separate_in_the_same_collection(self):
        self.build()
        with patch.object(AiSqlSchemaIndex, '_connection_identity', return_value='other-connection'):
            self.build()
            self.assertEqual(len(self.index.retrieve('mysql', '订单')['schema']['objects']), 2)
        self.assertEqual(len(self.collection.documents), 4)
        self.assertEqual(len(self.index.retrieve('mysql', '订单')['schema']['objects']), 2)

    def test_candidate_cache_has_a_limit_of_64_entries(self):
        self.schema['objects'] = [
            {'name': f'table_{index}', 'type': 'TABLE', 'columns': [], 'foreign_keys': [], 'unique_keys': []}
            for index in range(70)
        ]
        self.build()
        state = json.loads(self.redis.get(self.index._keys('mysql')['state']))
        for name in state['table_manifest']:
            self.index._candidate_schema('mysql', [name], state['table_manifest'], state['index_version'])
            self.clock.value += 0.01
        self.assertEqual(sum(':detail:' in key for key in self.redis.values), 64)

    def test_oversized_table_details_bypass_cache_without_breaking_generation_context(self):
        self.schema['objects'][0]['comment'] = 'X' * 262144
        self.build()
        self.index.retrieve('mysql', '订单', top_k=1, neighbor_limit=0)
        self.assertFalse(any(':detail:' in key for key in self.redis.values))
        self.schema_calls.clear()
        self.index.retrieve('mysql', '订单', top_k=1, neighbor_limit=0)
        self.assertEqual(self.schema_calls, [['orders']])

    def test_ddl_invalidation_fences_an_older_builder(self):
        _state, token, epoch = self.index.claim_build('mysql')
        self.assertTrue(self.index.invalidate('mysql', 'DDL 已修改结构'))
        self.index.build_claimed('mysql', token, epoch)
        status = self.index.get_status('mysql', check_freshness=False)
        self.assertEqual(status['status'], 'stale')
        self.assertFalse(status['can_generate'])

    def test_conditional_invalidation_does_not_mark_a_newer_index_stale(self):
        self.build()
        status = self.index.get_status('mysql', check_freshness=False)
        self.assertFalse(self.index.invalidate_if_version('mysql', 'older-schema', 'stale'))
        self.assertEqual(self.index.get_status('mysql', check_freshness=False)['index_version'], status['index_version'])

    def test_manual_refresh_has_a_cooldown_and_does_not_fence_an_active_builder(self):
        self.assertEqual(self.index.begin_refresh('mysql'), 'accepted')
        self.assertEqual(self.index.begin_refresh('mysql'), 'limited')
        _state, token, epoch = self.index.claim_build('mysql', force=True)
        self.assertIsNotNone(token)
        self.assertEqual(self.index.begin_refresh('mysql'), 'building')
        self.index.build_claimed('mysql', token, epoch)


@unittest.skipUnless(shutil.which('redis-server'), 'redis-server not installed')
class AiSqlIndexRedisIntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory(prefix='aisql-redis-qa-', dir='/private/tmp')
        cls.socket = str(Path(cls.directory.name) / 'redis.sock')
        from test.storage.network_guard import allow_unix_socket
        cls.enterClassContext(allow_unix_socket(cls.socket))
        cls.addClassCleanup(cls._close_fixture)
        cls.process = subprocess.Popen([
            shutil.which('redis-server'), '--port', '0', '--unixsocket', cls.socket,
            '--save', '', '--appendonly', 'no', '--dir', cls.directory.name,
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.redis = redis.Redis(unix_socket_path=cls.socket, decode_responses=True)
        for _ in range(100):
            if cls.process.poll() is not None:
                raise RuntimeError(f'isolated Redis exited with status {cls.process.returncode}')
            if not Path(cls.socket).exists():
                time.sleep(0.02)
                continue
            try:
                if cls.redis.ping():
                    return
            except redis.RedisError:
                time.sleep(0.02)
        raise RuntimeError('isolated Redis did not start')

    @classmethod
    def _close_fixture(cls):
        if getattr(cls, 'redis', None):
            cls.redis.close()
        if getattr(cls, 'process', None):
            cls.process.terminate()
            cls.process.wait(timeout=5)
        if getattr(cls, 'directory', None):
            cls.directory.cleanup()

    def test_real_redis_lua_fences_invalidated_builder(self):
        schema = {'database': 'mysql', 'objects': []}
        index = AiSqlSchemaIndex(lambda _database, names=None: schema, self.redis, lambda _database: FakeCollection())
        keys = index._keys('mysql')
        self.redis.delete(keys['state'], keys['lock'], keys['epoch'])
        _state, token, epoch = index.claim_build('mysql')
        self.assertTrue(index.invalidate('mysql', 'DDL changed schema'))
        index.build_claimed('mysql', token, epoch)
        self.assertEqual(index.get_status('mysql', check_freshness=False)['status'], 'stale')
        self.assertIsNone(self.redis.get(keys['lock']))
        self.assertEqual(index.begin_refresh('mysql'), 'accepted')
        self.assertEqual(index.begin_refresh('mysql'), 'limited')
        _state, refresh_token, refresh_epoch = index.claim_build('mysql', force=True)
        self.assertIsNotNone(refresh_token)
        self.assertEqual(index.begin_refresh('mysql'), 'building')
        index.build_claimed('mysql', refresh_token, refresh_epoch)

    def test_real_redis_draft_cache_is_bounded_and_versioned(self):
        from models.database_workbench.ai_sql_draft_cache import AiSqlDraftCache

        clock = FakeClock()
        cache = AiSqlDraftCache(lambda: self.redis, clock=clock)
        for index in range(70):
            clock.value += 1
            cache.put('mysql', 'isolated-v1', str(index), 'orders', 'SELECT 1')
        self.assertIsNone(cache.get('mysql', 'isolated-v1', '0', 'orders'))
        self.assertEqual(cache.get('mysql', 'isolated-v1', '69', 'orders'), 'SELECT 1')
        self.assertIsNone(cache.get('mysql', 'isolated-v2', '69', 'orders'))
        key, recent = cache._key('mysql', 'isolated-v1', '69', 'orders')
        self.assertLessEqual(self.redis.zcard(recent), 64)
        self.assertGreater(self.redis.ttl(key), 0)
        self.assertLessEqual(self.redis.ttl(key), 300)

    def test_real_chroma_incremental_versions_and_redis_candidate_cache(self):
        import chromadb
        from chromadb.config import Settings

        self.enterContext(patch('chromadb.telemetry.product.posthog.Posthog.capture'))

        class Embeddings:
            def __call__(self, input):
                return [[1.0, 0.5, 0.25] for _ in input]

        directory = tempfile.TemporaryDirectory(prefix='aisql-chroma-qa-', dir='/private/tmp')
        client = chromadb.PersistentClient(path=directory.name, settings=Settings(anonymized_telemetry=False))
        try:
            collection = client.create_collection('aisql_integration', embedding_function=Embeddings())
            source_calls = []
            tables = [
                {'name': 'orders', 'type': 'TABLE', 'columns': [{'name': 'id', 'type': 'INT'}]},
                {'name': 'customers', 'type': 'TABLE', 'columns': [{'name': 'id', 'type': 'INT'}]},
            ]

            def loader(database, names=None):
                source_calls.append(names)
                return {'database': database, 'objects': [item for item in tables if names is None or item['name'] in names]}

            index = AiSqlSchemaIndex(loader, self.redis, lambda _database: collection)
            keys = index._keys('mysql')
            self.redis.delete(*keys.values())
            _state, token, epoch = index.claim_build('mysql')
            index.build_claimed('mysql', token, epoch)
            self.assertEqual(index.get_status('mysql', False)['status'], 'ready')
            self.assertEqual(collection.count(), 2)
            source_calls.clear()
            index.retrieve('mysql', 'orders')
            self.assertEqual(len(source_calls), 1)
            source_calls.clear()
            index.retrieve('mysql', 'orders')
            self.assertEqual(source_calls, [])
            cache_keys = list(self.redis.scan_iter(index._prefix('mysql') + ':detail:*'))
            self.assertEqual(len(cache_keys), 2)
            self.assertTrue(all(0 < self.redis.ttl(key) <= 300 for key in cache_keys))
            tables[0]['comment'] = 'changed orders'
            index.invalidate('mysql')
            _state, token, epoch = index.claim_build('mysql')
            index.build_claimed('mysql', token, epoch)
            self.assertEqual(collection.count(), 2)
            self.assertEqual(len(index.retrieve('mysql', 'orders')['schema']['objects']), 2)
        finally:
            client._system.stop()
            directory.cleanup()


if __name__ == '__main__':
    unittest.main()

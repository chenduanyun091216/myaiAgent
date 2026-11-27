import copy
import unittest
from unittest.mock import patch

from models.database_workbench.metadata_cache import MetadataCache
from models.database_workbench.service import DatabaseWorkbenchError


class Source:
    def __init__(self):
        self.names = ['staff', 'old']
        self.calls = []
        self.fail = False
        self.fail_list = False
        self.ddl_calls = 0
        self.ddl_error = False
        self.properties_calls = 0

    def list_objects(self, database):
        self.calls.append('list')
        if self.fail_list:
            raise DatabaseWorkbenchError('object list unavailable')
        return {'database': database, 'tables': [{'name': n, 'type': 'BASE TABLE'} for n in self.names], 'views': [], 'routines': []}

    def get_object(self, database, name, kind, include_properties=None):
        self.calls.append((name, include_properties) if include_properties is not None else name)
        if self.fail:
            raise DatabaseWorkbenchError('metadata unavailable')
        value = {
            'database': database, 'name': name, 'object_type': 'TABLE', 'ddl': 'CREATE ' + name,
            **({'properties_loaded': include_properties} if include_properties is not None else {}),
        }
        if database == 'oracle':
            value.update(ddl='', ddl_loaded=False)
        return value

    def ai_sql_schema(self, database, names=None):
        return {'database': database, 'objects': []}

    def get_object_ddl(self, database, name, kind, table_detail=None):
        self.ddl_calls += 1
        if self.ddl_error:
            return {'database': database, 'name': name, 'object_type': 'TABLE', 'ddl': '', 'ddl_error': 'metadata unavailable'}
        return {'database': database, 'name': name, 'object_type': 'TABLE', 'ddl': 'CREATE ' + name}

    def get_oracle_table_properties(self, database, name):
        self.properties_calls += 1
        return {
            'name': name, 'properties_loaded': True,
            'indexes': [{'name': 'PK_' + name}], 'constraints': [],
            'foreign_keys': [], 'partitions': {'items': []},
        }


class MemoryCache(MetadataCache):
    """Exercise orchestration without connecting to application Redis."""
    def __init__(self, source):
        super().__init__(source)
        self.value = None
        self.busy = False

    def _read(self, database):
        return copy.deepcopy(self.value)

    def _claim(self, database):
        if self.busy:
            raise DatabaseWorkbenchError('刷新正在进行')
        return ('lock', 'token')

    def _publish(self, database, snapshot, claim):
        if not claim:
            return False
        self.value = copy.deepcopy(snapshot)
        return True

    def _release(self, claim):
        pass


class MetadataCacheTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('models.database_workbench.ai_sql_index.AiSqlSchemaIndex.refresh_object',
                                return_value=True))

    def test_list_refresh_reads_names_only_and_invalidates_details(self):
        source = Source()
        cache = MemoryCache(source)
        cache.list_objects('mysql', refresh=True)
        cache.get_object('mysql', 'staff', 'TABLE')
        self.assertIn('TABLE:staff', cache.value['details'])
        source.calls.clear()
        source.names = ['staff']
        cache.list_objects('mysql', refresh=True)
        self.assertEqual(source.calls, ['list'])
        self.assertEqual(cache.value['details'], {})
        self.assertEqual([item['name'] for item in cache.value['objects']['tables']], ['staff'])

    def test_failed_refresh_keeps_previous_snapshot(self):
        source = Source()
        cache = MemoryCache(source)
        cache.list_objects('mysql', refresh=True)
        cache.get_object('mysql', 'staff', 'TABLE')
        before = copy.deepcopy(cache.value)
        source.fail_list = True
        with self.assertRaises(DatabaseWorkbenchError):
            cache.list_objects('mysql', refresh=True)
        self.assertEqual(cache.value, before)

    def test_object_refresh_changes_only_requested_detail(self):
        source = Source()
        cache = MemoryCache(source)
        cache.list_objects('mysql', refresh=True)
        cache.get_object('mysql', 'staff', 'TABLE')
        cache.get_object('mysql', 'old', 'TABLE')
        source.calls.clear()
        cache.get_object('mysql', 'staff', 'TABLE', refresh=True)
        self.assertEqual(source.calls, ['staff'])
        self.assertIn('TABLE:old', cache.value['details'])

    def test_missing_cache_and_redis_unavailable_fall_back_to_database(self):
        source = Source()
        cache = MemoryCache(source)
        with patch.object(cache, '_claim', return_value=None):
            result = cache.get_object('mysql', 'staff', 'TABLE')
        self.assertEqual(result['name'], 'staff')
        self.assertEqual(result['_metadata_cache']['source'], 'database')
        self.assertIn('warning', result['_metadata_cache'])

    def test_all_object_types_are_loaded_only_when_requested_and_redis_failure_is_explicit(self):
        source = Source()
        source.list_objects = lambda database: {
            'database': database, 'tables': [],
            'views': [{'name': 'staff_view', 'type': 'VIEW'}],
            'routines': [{'name': 'proc', 'type': 'PROCEDURE'}, {'name': 'fn', 'type': 'FUNCTION'},
                         {'name': 'pkg', 'type': 'PACKAGE'}, {'name': 'pkg', 'type': 'PACKAGE BODY'}],
        }
        cache = MemoryCache(source)
        cache.list_objects('oracle', refresh=True)
        self.assertEqual(cache.value['details'], {})
        source.calls.clear()
        cache.get_object('oracle', 'proc', 'PROCEDURE')
        self.assertEqual(source.calls, ['proc'])
        self.assertEqual(set(cache.value['details']), {'PROCEDURE:proc'})

    def test_partial_oracle_table_detail_is_refreshed_when_full_metadata_is_requested(self):
        source = Source()
        cache = MemoryCache(source)
        cache.list_objects('oracle', refresh=True)
        source.calls.clear()

        partial = cache.get_object('oracle', 'staff', 'TABLE', include_properties=False)
        self.assertFalse(partial['properties_loaded'])
        self.assertEqual(source.calls, [('staff', False)])

        full = cache.get_object('oracle', 'staff', 'TABLE')
        self.assertTrue(full['properties_loaded'])
        self.assertEqual(source.calls, [('staff', False), ('staff', True)])

    def test_all_loaded_object_details_remain_cached_until_list_refresh(self):
        source = Source()
        source.names = [f'table_{index}' for index in range(70)]
        cache = MemoryCache(source)
        cache.list_objects('mysql', refresh=True)
        for name in source.names:
            cache.get_object('mysql', name, 'TABLE')
        self.assertEqual(len(cache.value['details']), 70)
        self.assertIn('TABLE:table_0', cache.value['details'])
        self.assertIn('TABLE:table_69', cache.value['details'])

    def test_table_ddl_is_cached_with_object_detail_until_list_refresh(self):
        source = Source()
        cache = MemoryCache(source)
        cache.list_objects('oracle', refresh=True)
        cache.get_object('oracle', 'staff', 'TABLE', include_properties=False)

        first = cache.get_object_ddl('oracle', 'staff', 'TABLE')
        reopened = cache.get_object('oracle', 'staff', 'TABLE', include_properties=False)
        second = cache.get_object_ddl('oracle', 'staff', 'TABLE')

        self.assertEqual(first['ddl'], 'CREATE staff')
        self.assertEqual(reopened['ddl'], 'CREATE staff')
        self.assertEqual(second['_metadata_cache']['source'], 'redis')
        self.assertEqual(source.ddl_calls, 1)
        self.assertTrue(cache.value['details']['TABLE:staff']['value']['ddl_loaded'])

        cache.get_object_ddl('oracle', 'staff', 'TABLE', refresh=True)
        self.assertEqual(source.ddl_calls, 2)

        cache.get_object('oracle', 'staff', 'TABLE', refresh=True, include_properties=False)
        self.assertFalse(cache.value['details']['TABLE:staff']['value']['ddl_loaded'])
        cache.get_object_ddl('oracle', 'staff', 'TABLE')
        self.assertEqual(source.ddl_calls, 3)

        cache.list_objects('oracle', refresh=True)
        cache.get_object('oracle', 'staff', 'TABLE', include_properties=False)
        cache.get_object_ddl('oracle', 'staff', 'TABLE')
        self.assertEqual(source.ddl_calls, 4)

    def test_failed_table_ddl_is_not_cached(self):
        source = Source()
        source.ddl_error = True
        cache = MemoryCache(source)
        cache.list_objects('oracle', refresh=True)
        cache.get_object('oracle', 'staff', 'TABLE', include_properties=False)

        cache.get_object_ddl('oracle', 'staff', 'TABLE')
        cache.get_object_ddl('oracle', 'staff', 'TABLE')

        self.assertEqual(source.ddl_calls, 2)
        self.assertFalse(cache.value['details']['TABLE:staff']['value'].get('ddl_loaded', False))

    def test_oracle_table_properties_are_cached_and_reloaded_after_object_refresh(self):
        source = Source()
        cache = MemoryCache(source)
        cache.list_objects('oracle', refresh=True)
        cache.get_object('oracle', 'STAFF', 'TABLE', include_properties=False)

        first = cache.get_oracle_table_properties('oracle', 'STAFF')
        second = cache.get_oracle_table_properties('oracle', 'STAFF')

        self.assertEqual(first['indexes'][0]['name'], 'PK_STAFF')
        self.assertEqual(second['_metadata_cache']['source'], 'redis')
        self.assertEqual(source.properties_calls, 1)
        self.assertTrue(cache.value['details']['TABLE:STAFF']['value']['properties_loaded'])

        cache.get_object('oracle', 'STAFF', 'TABLE', refresh=True, include_properties=False)
        self.assertFalse(cache.value['details']['TABLE:STAFF']['value']['properties_loaded'])
        cache.get_oracle_table_properties('oracle', 'STAFF')
        self.assertEqual(source.properties_calls, 2)

    def test_oracle_properties_request_populates_missing_detail_cache(self):
        source = Source()
        cache = MemoryCache(source)
        cache.list_objects('oracle', refresh=True)

        result = cache.get_oracle_table_properties('oracle', 'STAFF')

        self.assertEqual(result['_metadata_cache']['source'], 'redis')
        self.assertTrue(cache.value['details']['TABLE:STAFF']['value']['properties_loaded'])
        self.assertEqual(source.calls, ['list', ('STAFF', True)])

    def test_actual_redis_errors_use_database_without_claiming_shared_update(self):
        from redis.exceptions import ConnectionError
        from unittest.mock import Mock
        client = Mock()
        client.get.side_effect = ConnectionError('offline')
        client.set.side_effect = ConnectionError('offline')
        cache = MetadataCache(Source(), client)
        result = cache.list_objects('mysql')
        self.assertEqual(result['_metadata_cache']['source'], 'database')
        self.assertIn('warning', result['_metadata_cache'])
        client.eval.assert_not_called()

    def test_lock_contention_does_not_overwrite_snapshot(self):
        source = Source()
        cache = MemoryCache(source)
        cache.list_objects('mysql', refresh=True)
        cache.busy = True
        self.assertEqual(cache.list_objects('mysql')['tables'][0]['name'], 'staff')
        with self.assertRaises(DatabaseWorkbenchError):
            cache.list_objects('mysql', refresh=True)


if __name__ == '__main__':
    unittest.main()

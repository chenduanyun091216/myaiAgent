import asyncio
import unittest
from unittest.mock import Mock, patch

import httpx
from fastapi import FastAPI

from common_tools.view import common_tools_router
from models.database_workbench.service import DatabaseWorkbenchPartialError
from views.database_workbench_view import database_workbench_router


class MetadataCacheApiTest(unittest.TestCase):
    def setUp(self):
        from views import database_workbench_view as view
        from models.database_workbench.metadata_cache import MetadataCache
        self.enterContext(patch.object(view, '_online_service', side_effect=lambda: view._service()))
        self.enterContext(patch.object(view, 'MetadataCache', MetadataCache))

    def test_force_refresh_is_forwarded_and_requires_login(self):
        app = FastAPI()
        app.include_router(database_workbench_router)
        cache = Mock()
        cache.list_objects.return_value = {'tables': [], 'views': [], 'routines': []}
        cache.get_object.return_value = {'name': 'staff'}
        cache.get_oracle_table_properties.return_value = {'name': 'STAFF', 'properties_loaded': True}

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                with patch('views.database_workbench_view.MetadataCache', return_value=cache), \
                     patch('views.database_workbench_view._service'), \
                     patch('views.database_workbench_view.approved_manager_user', return_value={'username': 'user', 'status': 'approved', 'allowed_menus': ['data-distribution:query']}):
                    for path, body in [
                        ('01', {'database': 'mysql', 'refresh': True}),
                        ('02', {'database': 'mysql', 'name': 'staff', 'object_type': 'TABLE', 'refresh': True}),
                        ('14', {'database': 'oracle', 'name': 'STAFF'}),
                    ]:
                        response = await client.post('/jxai/apijson/manager/r/' + path, json=body)
                        self.assertEqual(response.status_code, 200)
                    cache.list_objects.assert_called_once_with('mysql', True)
                    cache.get_object.assert_called_once_with('mysql', 'staff', 'TABLE', True, True)
                    cache.get_oracle_table_properties.assert_called_once_with('oracle', 'STAFF')
                cache.reset_mock()
                with patch('views.database_workbench_view.approved_manager_user', return_value=None):
                    response = await client.post('/jxai/apijson/manager/r/01', json={'refresh': True})
                    self.assertEqual(response.status_code, 401)
                    cache.list_objects.assert_not_called()
        asyncio.run(check())

    def test_completion_endpoint_forwards_prefix_and_table_context(self):
        app = FastAPI()
        app.include_router(database_workbench_router)
        service = Mock()
        service.completion_catalog.return_value = {
            'database': 'mysql', 'tables': [], 'columns': [{'name': 'staff_id', 'type': '字段', 'description': '员工编号'}],
        }

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                with patch('views.database_workbench_view._service', return_value=service), \
                     patch('views.database_workbench_view.approved_manager_user', return_value={'username': 'user', 'status': 'approved', 'allowed_menus': ['data-distribution:query']}):
                    response = await client.post('/jxai/apijson/manager/r/09', json={
                        'database': 'mysql', 'prefix': 'id', 'table': 'staff', 'tables_only': False,
                    })
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()['columns'][0]['description'], '员工编号')
                service.completion_catalog.assert_called_once_with('mysql', 'id', 'staff', False)
                with patch('views.database_workbench_view._service', return_value=service), \
                     patch('views.database_workbench_view.approved_manager_user', return_value={'username': 'sql2api-user', 'status': 'approved', 'allowed_menus': ['data-distribution:sql2api']}):
                    response = await client.post('/jxai/apijson/manager/r/09', json={
                        'database': 'mysql', 'prefix': 'id', 'table': 'staff', 'tables_only': False,
                    })
                self.assertEqual(response.status_code, 200)
        asyncio.run(check())

    def test_completion_endpoint_requires_login(self):
        app = FastAPI()
        app.include_router(database_workbench_router)

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                with patch('views.database_workbench_view.approved_manager_user', return_value=None), \
                     patch('views.database_workbench_view._service') as service:
                    response = await client.post('/jxai/apijson/manager/r/09', json={'database': 'mysql', 'prefix': 'sta'})
                self.assertEqual(response.status_code, 401)
                service.assert_not_called()
        asyncio.run(check())

    def test_schema_success_and_partial_failure_refresh_cache_without_masking_outcome(self):
        app = FastAPI()
        app.include_router(database_workbench_router)
        service = Mock()

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                with patch('views.database_workbench_view._service', return_value=service), \
                     patch('views.database_workbench_view.approved_manager_user', return_value={'username': 'user', 'status': 'approved', 'allowed_menus': ['data-distribution:query']}), \
                     patch('views.database_workbench_view.refresh_after_ddl', return_value='cache unavailable') as refresh:
                    service.apply_table_changes.return_value = {'success': True, 'affected_statements': 1}
                    response = await client.post('/jxai/apijson/manager/r/05', json={'database': 'mysql'})
                    self.assertEqual(response.status_code, 200)
                    self.assertTrue(response.json()['success'])
                    self.assertEqual(response.json()['cache_warning'], 'cache unavailable')
                    refresh.assert_called_once_with('mysql', None, 'TABLE')
                    refresh.reset_mock()
                    service.apply_table_changes.side_effect = DatabaseWorkbenchPartialError('second DDL failed', 1)
                    response = await client.post('/jxai/apijson/manager/r/05', json={'database': 'mysql'})
                    self.assertEqual(response.status_code, 500)
                    self.assertTrue(response.json()['partial'])
                    refresh.assert_called_once_with('mysql', None, 'TABLE')
        asyncio.run(check())

    def test_common_tools_ddl_refreshes_but_select_does_not(self):
        app = FastAPI()
        app.include_router(common_tools_router)
        service = Mock()

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                with patch('common_tools.view._service', return_value=service), \
                     patch('common_tools.view._current_user', return_value={'username': 'user', 'status': 'approved', 'allowed_menus': ['data-distribution:query']}), \
                     patch('models.database_workbench.async_metadata_cache.refresh_after_ddl', return_value='refresh pending') as refresh:
                    for kind in ('create', 'create table', 'create view', 'create procedure', 'alter', 'drop', 'truncate'):
                        service.execute_database.return_value = {'success': True, 'statement_type': kind}
                        response = await client.post('/jxai/apijson/manager/common-tools/r/01', json={'database': 'mysql'})
                        self.assertEqual(response.status_code, 200)
                        self.assertEqual(response.json()['cache_warning'], 'refresh pending')
                    self.assertEqual(refresh.call_count, 7)
                    refresh.reset_mock()
                    service.execute_database.return_value = {'success': True, 'statement_type': 'select'}
                    response = await client.post('/jxai/apijson/manager/common-tools/r/01', json={'database': 'mysql'})
                    self.assertEqual(response.status_code, 200)
                    refresh.assert_not_called()
        asyncio.run(check())

    def test_mysql_ddl_cache_and_index_refresh_overlap(self):
        from models.database_workbench.async_metadata_cache import refresh_after_ddl

        async def check():
            listing = asyncio.Event()
            indexing = asyncio.Event()
            list_published = False

            class Cache:
                async def list_objects(self, database, refresh):
                    nonlocal list_published
                    self.assert_called = (database, refresh)
                    listing.set()
                    await indexing.wait()
                    list_published = True
                    return {'_metadata_cache': {}}

                async def get_object(self, database, name, kind, refresh, *, refresh_index):
                    self.detail_call = (database, name, kind, refresh, refresh_index, list_published)
                    return {'_metadata_cache': {'warning': '对象详情未缓存'}}

            async def update_index(database, name, old_name):
                self.assertEqual((database, name, old_name), ('mysql', 'new_table', 'old_table'))
                indexing.set()
                await listing.wait()
                return False

            cache = Cache()
            with patch('models.database_workbench.async_metadata_cache.AsyncMetadataCache', return_value=cache), \
                 patch('models.database_workbench.async_metadata_cache._refresh_index', side_effect=update_index):
                warning = await asyncio.wait_for(
                    refresh_after_ddl('mysql', 'new_table', old_name='old_table'), timeout=1,
                )
            self.assertEqual(cache.assert_called, ('mysql', True))
            self.assertEqual(cache.detail_call, ('mysql', 'new_table', 'TABLE', True, False, True))
            self.assertIn('对象详情未缓存', warning)
            self.assertIn('SQL AI 索引未就绪', warning)

        asyncio.run(check())


if __name__ == '__main__':
    unittest.main()

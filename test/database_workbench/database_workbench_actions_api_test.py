import asyncio
import io
import unittest
from unittest.mock import Mock, patch

import httpx
from fastapi import FastAPI

from common_tools.service import WriteConfirmationRequired
from views.database_workbench_view import database_workbench_router


class ActionsApiTest(unittest.TestCase):
    def setUp(self):
        from views import database_workbench_view as view
        from models.database_workbench.async_service import AsyncDatabaseWorkbenchService
        from utils.async_boundary import call_service

        class Adapter(AsyncDatabaseWorkbenchService):
            async def _operate(self, database, operation):
                return await call_service(operation, view._service())

        self.enterContext(patch.object(view, '_online_service', return_value=Adapter()))

    def test_export_auth_file_headers_and_cleanup(self):
        app = FastAPI()
        app.include_router(database_workbench_router)
        content = app.openapi()['paths']['/jxai/apijson/manager/r/08']['post']['responses']['200']['content']
        self.assertEqual(set(content), {'text/csv', 'application/json'})
        self.assertEqual(content['text/csv']['schema']['format'], 'binary')
        self.assertEqual(content['application/json']['schema']['type'], 'object')
        output = io.BytesIO(b'\xef\xbb\xbfid,text\r\n1,test\r\n')
        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                with patch('views.database_workbench_view.approved_manager_user', return_value=None):
                    for path in ('08', '07'):
                        response = await client.post('/jxai/apijson/manager/r/' + path, json={})
                        self.assertEqual(response.status_code, 401)
                with patch('views.database_workbench_view.approved_manager_user', return_value={'username': 'user', 'status': 'approved', 'is_admin': False, 'allowed_menus': ['data-distribution:query']}), \
                     patch('models.database_workbench.async_export.probe_export_data') as probe, \
                     patch('models.database_workbench.async_export.export_data') as denied_export:
                    denied = await client.post('/jxai/apijson/manager/r/08', json={'database': 'mysql', 'view': 'staff_view'})
                    self.assertEqual(denied.status_code, 403)
                    self.assertEqual(denied.json()['error'], '无权导出数据，仅管理员可操作')
                    probe.assert_not_called()
                    denied_export.assert_not_called()
                with patch('views.database_workbench_view.approved_manager_user', return_value={'username': 'user', 'status': 'approved', 'is_admin': True, 'allowed_menus': ['data-distribution:query']}), \
                     patch('views.database_workbench_view._service'), \
                     patch('models.database_workbench.async_export.probe_export_data', return_value={'rows': 1, 'truncated': False}), \
                     patch('models.database_workbench.async_export.export_data', return_value={'file': output, 'filename': 'query.csv', 'rows': 1, 'truncated': False}) as export:
                    response = await client.post('/jxai/apijson/manager/r/08', json={'database': 'mysql', 'view': 'staff_view'})
                    self.assertEqual(response.status_code, 200)
                    self.assertIn('text/csv', response.headers['content-type'])
                    self.assertEqual(response.headers['x-export-rows'], '1')
                    self.assertIn('attachment;', response.headers['content-disposition'])
                    self.assertEqual(response.content.decode('utf-8-sig'), 'id,text\r\n1,test\r\n')
                    self.assertTrue(output.closed)
                    self.assertEqual(export.call_args.args[3:], (None, 'staff_view'))
        asyncio.run(check())

    def test_table_confirmation_and_success_refresh_cache(self):
        app = FastAPI()
        app.include_router(database_workbench_router)
        tools = Mock()
        tools.execute_database.side_effect = [WriteConfirmationRequired('drop', 'DROP TABLE `staff`'), {'success': True}]
        source = Mock()
        from models.database_workbench.service import DatabaseWorkbenchService
        source._database = DatabaseWorkbenchService._database
        source._quote_identifier = DatabaseWorkbenchService._quote_identifier
        source._table_exists.return_value = True
        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                with patch('views.database_workbench_view.approved_manager_user', return_value={'username': 'user', 'status': 'approved', 'allowed_menus': ['data-distribution:query']}), \
                     patch('views.database_workbench_view._service', return_value=source), \
                     patch('common_tools.service.CommonToolsService', return_value=tools), \
                     patch('views.database_workbench_view.refresh_after_ddl', return_value=None) as refresh:
                    body = {'database': 'mysql', 'table': 'staff', 'action': 'drop'}
                    first = await client.post('/jxai/apijson/manager/r/07', json=body)
                    self.assertEqual(first.status_code, 409)
                    refresh.assert_not_called()
                    response = await client.post('/jxai/apijson/manager/r/07', json={**body, 'confirm_write': True})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(tools.execute_database.call_args.args[-1], True)
                    refresh.assert_called_once_with('mysql', 'staff', 'TABLE', None, deleted=True)
        asyncio.run(check())

    def test_view_drop_confirmation_and_success_refresh_cache(self):
        app = FastAPI()
        app.include_router(database_workbench_router)
        tools = Mock()
        tools.execute_database.side_effect = [WriteConfirmationRequired('drop', 'DROP VIEW `staff_view`'), {'success': True}]
        source = Mock()
        from models.database_workbench.service import DatabaseWorkbenchService
        source._database = DatabaseWorkbenchService._database
        source._quote_identifier = DatabaseWorkbenchService._quote_identifier
        source._view_exists.return_value = True

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                with patch('views.database_workbench_view.approved_manager_user', return_value={'username': 'user', 'status': 'approved', 'allowed_menus': ['data-distribution:query']}), \
                     patch('views.database_workbench_view._service', return_value=source), \
                     patch('common_tools.service.CommonToolsService', return_value=tools), \
                     patch('views.database_workbench_view.refresh_after_ddl', return_value=None) as refresh:
                    body = {'database': 'mysql', 'table': 'staff_view', 'object_type': 'VIEW', 'action': 'drop'}
                    first = await client.post('/jxai/apijson/manager/r/07', json=body)
                    self.assertEqual(first.status_code, 409)
                    response = await client.post('/jxai/apijson/manager/r/07', json={**body, 'confirm_write': True})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(tools.execute_database.call_args.args[3], 'DROP VIEW `staff_view`')
                    self.assertEqual(tools.execute_database.call_args.args[-1], True)
                    refresh.assert_called_once_with('mysql', 'staff_view', 'VIEW', None, deleted=True)
        asyncio.run(check())

    def test_mysql_procedure_replace_confirmation_and_recovery_response(self):
        app = FastAPI()
        app.include_router(database_workbench_router)
        source = Mock()
        tools = Mock()
        original = 'CREATE PROCEDURE refresh_staff() SELECT 1'
        from models.database_workbench.actions import MysqlProcedureReplaceError
        action = Mock(side_effect=[
            WriteConfirmationRequired('drop procedure', 'DROP PROCEDURE `refresh_staff`'),
            {'success': True, 'duration_ms': 2},
        ])

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                with patch('views.database_workbench_view.approved_manager_user', return_value=None):
                    unauthorized = await client.post('/jxai/apijson/manager/r/10', json={})
                    self.assertEqual(unauthorized.status_code, 401)
                with patch('views.database_workbench_view.approved_manager_user', return_value={'username': 'user', 'status': 'approved', 'allowed_menus': ['data-distribution:query']}), \
                     patch('views.database_workbench_view._service', return_value=source), \
                     patch('common_tools.service.CommonToolsService', return_value=tools), \
                     patch('models.database_workbench.actions.replace_mysql_procedure', action), \
                     patch('views.database_workbench_view.refresh_after_ddl', return_value=None) as refresh:
                    body = {'database': 'mysql', 'name': 'refresh_staff', 'sql': original}
                    first = await client.post('/jxai/apijson/manager/r/10', json=body)
                    self.assertEqual(first.status_code, 409)
                    self.assertTrue(first.json()['requires_confirmation'])
                    response = await client.post('/jxai/apijson/manager/r/10', json={**body, 'confirm_write': True})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json()['duration_ms'], 2)
                    self.assertEqual(action.call_args.args[-1], True)
                    refresh.assert_called_once_with('mysql', 'refresh_staff', 'PROCEDURE')

                action.side_effect = MysqlProcedureReplaceError('restore failed', False, original)
                with patch('views.database_workbench_view.approved_manager_user', return_value={'username': 'user', 'status': 'approved', 'allowed_menus': ['data-distribution:query']}), \
                     patch('views.database_workbench_view._service', return_value=source), \
                     patch('common_tools.service.CommonToolsService', return_value=tools), \
                     patch('models.database_workbench.actions.replace_mysql_procedure', action), \
                     patch('views.database_workbench_view.refresh_after_ddl', return_value=None) as refresh:
                    response = await client.post('/jxai/apijson/manager/r/10', json={**body, 'confirm_write': True})
                    self.assertEqual(response.status_code, 500)
                    self.assertTrue(response.json()['partial'])
                    self.assertEqual(response.json()['recovery_ddl'], original)
                    refresh.assert_called_once_with('mysql', 'refresh_staff', 'PROCEDURE')

        asyncio.run(check())


if __name__ == '__main__':
    unittest.main()

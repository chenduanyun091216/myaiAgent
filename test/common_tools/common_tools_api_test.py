import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import FastAPI

from common_tools.service import CommonToolsService, WriteConfirmationRequired
from common_tools.view import common_tools_router


class Service:
    def __init__(self):
        self.database_calls = []
        self.page_counts = []
        self.page_sizes = []
        self.aes_calls = []

    def aes(self, *args):
        self.aes_calls.append(args)
        return {'success': True, 'output': 'encoded'}

    def execute_database(self, username, is_admin, database, sql, confirm_write, page=1, include_total=False, *, page_count=1, page_size=50):
        self.database_calls.append((database, sql, page, include_total))
        self.page_counts.append(page_count)
        self.page_sizes.append(page_size)
        if sql.lstrip().lower().startswith('select'):
            return {'success': True, 'rows': [], 'columns': ['id'], 'has_more': False}
        if not confirm_write:
            raise WriteConfirmationRequired('update', sql)
        return {'success': True, 'affected_rows': 2}

    def format_sql(self, database, sql):
        return {'success': True, 'database': database, 'sql': 'SELECT 1'}

    def run_python(self, code, input_data, files, created_by):
        if files:
            from common_tools.service import CommonToolsError
            raise CommonToolsError('Python代码不支持文件输入或文件操作')
        return {'success': True, 'code': code, 'input': input_data, 'files': [{'filename': files[0]['name']}], 'created_by': created_by}


class CommonToolsApiTest(unittest.TestCase):

    def test_aes_route_requires_login_and_returns_service_result(self):
        app = FastAPI()
        app.include_router(common_tools_router)

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                with patch('common_tools.view._current_user', return_value=None):
                    self.assertEqual((await client.post('/myai/apijson/manager/common-tools/crypto/aes', json={})).status_code, 401)
                with patch('common_tools.view._current_user', return_value={'username': 'alice'}), \
                     patch('common_tools.view._service', return_value=Service()):
                    response = await client.post('/myai/apijson/manager/common-tools/crypto/aes', json={})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json()['output'], 'encoded')

        asyncio.run(check())

    def test_aes_route_uses_cookie_default_key_when_key_is_blank(self):
        app = FastAPI()
        app.include_router(common_tools_router)

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                service = Service()
                with patch('common_tools.view._current_user', return_value={'username': 'alice'}), \
                     patch('common_tools.view.config.COOKIE_AES_KEY', 'c5ce58b33c3a018d'), \
                     patch('common_tools.view._service', return_value=service):
                    response = await client.post(
                        '/myai/apijson/manager/common-tools/crypto/aes',
                        json={'operation': 'decrypt', 'mode': 'ecb', 'key': '  ', 'key_encoding': 'base64', 'data': 'ciphertext'},
                    )
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(service.aes_calls[0], ('decrypt', 'ecb', 'c5ce58b33c3a018d', 'ciphertext', 'utf8', ''))

        asyncio.run(check())

    def test_database_route_exposes_confirmation_boundary(self):
        app = FastAPI()
        app.include_router(common_tools_router)

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                with patch('common_tools.view._current_user', return_value={'username': 'admin', 'status': 'approved', 'is_admin': True}), \
                     patch('common_tools.view._service', return_value=Service()):
                    first = await client.post('/myai/apijson/manager/common-tools/r/01', json={'database': 'mysql', 'sql': 'UPDATE t SET a=1'})
                    self.assertEqual(first.status_code, 409)
                    self.assertTrue(first.json()['requires_confirmation'])
                    second = await client.post('/myai/apijson/manager/common-tools/r/01', json={'database': 'mysql', 'sql': 'UPDATE t SET a=1', 'confirm_write': True})
                    self.assertEqual(second.status_code, 200)
                    self.assertEqual(second.json()['affected_rows'], 2)

                    service = Service()
                    with patch('common_tools.view._service', return_value=service):
                        page = await client.post('/myai/apijson/manager/common-tools/r/01', json={'database': 'mysql', 'sql': 'SELECT id FROM t', 'page': 2})
                    self.assertEqual(page.status_code, 200)
                    self.assertEqual(service.database_calls, [('mysql', 'SELECT id FROM t', 2, False)])
                    with patch('common_tools.view._service', return_value=service):
                        counted = await client.post('/myai/apijson/manager/common-tools/r/01', json={'database': 'mysql', 'sql': 'SELECT id FROM t', 'include_total': True})
                    self.assertEqual(counted.status_code, 200)
                    self.assertEqual(service.database_calls[-1], ('mysql', 'SELECT id FROM t', 1, True))
                    with patch('common_tools.view._service', return_value=service):
                        batched = await client.post('/myai/apijson/manager/common-tools/r/01', json={
                            'database': 'mysql', 'sql': 'SELECT id FROM t', 'page': 2, 'page_count': 5, 'page_size': 20,
                        })
                    self.assertEqual(batched.status_code, 200)
                    self.assertEqual(service.database_calls[-1], ('mysql', 'SELECT id FROM t', 2, False))
                    self.assertEqual(service.page_counts[-1], 5)
                    self.assertEqual(service.page_sizes, [50, 50, 20])

        asyncio.run(check())

    def test_database_route_returns_sql_parse_error_before_write_confirmation(self):
        app = FastAPI()
        app.include_router(common_tools_router)
        service = CommonToolsService(
            mysql_client=object(), oracle_client=object(), orm_client=object(), file_storage_service=object(),
        )

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                with patch('common_tools.view._current_user', return_value={'username': 'admin', 'status': 'approved', 'is_admin': True}), \
                     patch('common_tools.view._service', return_value=SimpleNamespace(execute_database=service.execute_database)):
                    for database, sql in (
                        ('mysql', 'UPDATE staff\nSET name ='),
                        ('oracle', 'INSERT INTO staff (id)\nVALUES ('),
                        ('mysql', 'DELETE FROM staff\nWHERE'),
                        ('oracle', 'MERGE INTO staff\nUSING'),
                    ):
                        with self.subTest(database=database, sql=sql):
                            response = await client.post('/myai/apijson/manager/common-tools/r/01', json={
                                'database': database, 'sql': sql,
                            })
                            self.assertEqual(response.status_code, 400)
                            self.assertRegex(response.json()['error'], 'SQL 解析失败.*第 2 行.*列')
                            self.assertNotIn('requires_confirmation', response.json())

        asyncio.run(check())

    def test_database_route_accepts_stop_request_without_running_sql(self):
        app = FastAPI()
        app.include_router(common_tools_router)

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                with patch('common_tools.view._current_user', return_value={'username': 'alice', 'status': 'approved', 'allowed_menus': ['data-distribution:query']}), \
                     patch('common_tools.view.request_query_cancellation') as cancel:
                    response = await client.post(
                        '/myai/apijson/manager/common-tools/r/01',
                        json={'cancel_query_id': 'a' * 32},
                    )
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json(), {'success': True, 'cancel_requested': True})
                    cancel.assert_called_once_with('alice', 'a' * 32)

                    from common_tools.query_cancellation import QueryCancellationUnavailable
                    cancel.side_effect = QueryCancellationUnavailable('无法发送停止信号，SQL 仍在执行')
                    failed = await client.post(
                        '/myai/apijson/manager/common-tools/r/01',
                        json={'cancel_query_id': 'b' * 32},
                    )
                    self.assertEqual(failed.status_code, 503)
                    self.assertFalse(failed.json()['success'])
                    self.assertIn('仍在执行', failed.json()['error'])

        asyncio.run(check())

    def test_database_route_forwards_query_id_and_reports_cancelled_execution(self):
        app = FastAPI()
        app.include_router(common_tools_router)
        query_id = 'c' * 32

        class CancelledService:
            def __init__(self):
                self.query_id = None

            def execute_database(self, username, is_admin, database, sql, confirm_write, page=1, include_total=False, query_id=None):
                self.query_id = query_id
                from common_tools.query_cancellation import SqlQueryCancelled
                raise SqlQueryCancelled('SQL 已停止')

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                service = CancelledService()
                with patch('common_tools.view._current_user', return_value={'username': 'alice', 'status': 'approved', 'allowed_menus': ['data-distribution:query']}), \
                     patch('common_tools.view._service', return_value=service):
                    response = await client.post(
                        '/myai/apijson/manager/common-tools/r/01',
                        json={'database': 'mysql', 'sql': 'SELECT 1', 'query_id': query_id},
                    )
                    self.assertEqual(response.status_code, 409)
                    self.assertEqual(response.json(), {'success': False, 'error': 'SQL 已停止', 'cancelled': True})
                    self.assertEqual(service.query_id, query_id)

        asyncio.run(check())

    def test_database_route_requires_query_permission_and_keeps_legacy_alias(self):
        app = FastAPI()
        app.include_router(common_tools_router)

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                user = {'username': 'alice', 'status': 'approved', 'is_admin': False, 'allowed_menus': ['dashboard', 'common-tools:aes']}
                with patch('common_tools.view._current_user', return_value=user), \
                     patch('common_tools.view._service', side_effect=AssertionError('unauthorized request reached SQL service')):
                    denied = await client.post('/myai/apijson/manager/common-tools/r/01', json={'database': 'mysql', 'sql': 'SELECT 1'})
                self.assertEqual(denied.status_code, 403)

                legacy_user = {'username': 'legacy', 'status': 'approved', 'is_admin': False, 'allowed_menus': ['dashboard', 'common-tools:database']}
                with patch('common_tools.view._current_user', return_value=legacy_user), \
                     patch('common_tools.view._service', return_value=Service()):
                    allowed = await client.post('/myai/apijson/manager/common-tools/r/01', json={'database': 'mysql', 'sql': 'SELECT 1'})
                self.assertEqual(allowed.status_code, 200)

                query_user = {'username': 'query-user', 'status': 'approved', 'is_admin': False, 'allowed_menus': ['dashboard', 'data-distribution:query']}
                with patch('common_tools.view._current_user', return_value=query_user), \
                     patch('common_tools.view._service', return_value=Service()):
                    query = await client.post('/myai/apijson/manager/common-tools/r/01', json={'database': 'mysql', 'sql': 'SELECT 1'})
                self.assertEqual(query.status_code, 200)

                workbench_user = {'username': 'workbench', 'status': 'approved', 'is_admin': False, 'allowed_menus': ['dashboard', 'data-distribution:database-workbench']}
                with patch('common_tools.view._current_user', return_value=workbench_user), \
                     patch('common_tools.view._service', side_effect=AssertionError('retired permission reached SQL service')):
                    workbench_query = await client.post('/myai/apijson/manager/common-tools/r/01', json={'database': 'mysql', 'sql': 'SELECT 1'})
                self.assertEqual(workbench_query.status_code, 403)

        asyncio.run(check())

    def test_database_format_route_requires_login_and_returns_formatted_sql(self):
        app = FastAPI()
        app.include_router(common_tools_router)

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                with patch('common_tools.view._current_user', return_value=None):
                    self.assertEqual((await client.post('/myai/apijson/manager/common-tools/database/format', json={})).status_code, 401)
                with patch('common_tools.view._current_user', return_value={'username': 'alice'}), \
                     patch('common_tools.view._service', return_value=Service()):
                    response = await client.post('/myai/apijson/manager/common-tools/database/format', json={'database': 'mysql', 'sql': 'select 1'})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json()['sql'], 'SELECT 1')

        asyncio.run(check())

    def test_python_route_rejects_uploaded_files(self):
        app = FastAPI()
        app.include_router(common_tools_router)

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                with patch('common_tools.view._current_user', return_value={'username': 'alice'}), \
                     patch('common_tools.view._service', return_value=Service()):
                    response = await client.post(
                        '/myai/apijson/manager/common-tools/python/run',
                        data={'code': 'output = input_data', 'input': '{"value": 1}'},
                        files={'files': ('notes.txt', b'hello', 'text/plain')},
                    )
                    self.assertEqual(response.status_code, 400)
                    self.assertIn('不支持文件输入', response.json()['error'])

        asyncio.run(check())


if __name__ == '__main__':
    unittest.main()

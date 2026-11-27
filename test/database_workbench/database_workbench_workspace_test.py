import asyncio
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path

import httpx
from fastapi import FastAPI

from test.storage.support import isolated_storage
from views.database_workbench_view import database_workbench_router
from test.auth.api_response_integration_test import _AsyncResourceFixture
from test.storage.network_guard import network_guard


class WorkspaceTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(network_guard())

    def test_durable_account_isolation_validation_and_auth(self):
        app = FastAPI()
        app.include_router(database_workbench_router)
        workspace = {'database': 'oracle', 'queries': [
            {'id': 3, 'name': '查询 3', 'sql': 'SELECT 1 FROM dual;', 'pinned': True, 'result': {'rows': ['private']}},
            {'id': 7, 'name': '查询 7', 'sql': ''}], 'activeId': 7}

        async def check(redis):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                with patch('views.database_workbench_view.approved_manager_user', return_value=None):
                    self.assertEqual((await client.post('/jxai/apijson/manager/r/11', json={})).status_code, 401)
                    self.assertEqual((await client.post('/jxai/apijson/manager/r/12', json=workspace)).status_code, 401)
                with patch('views.database_workbench_view.approved_manager_user', return_value={'username': 'alice', 'status': 'approved', 'allowed_menus': ['data-distribution:query']}):
                    self.assertEqual((await client.post('/jxai/apijson/manager/r/12', json=workspace)).status_code, 200)
                    redis.values.clear()
                    saved = (await client.post('/jxai/apijson/manager/r/11', json={'database': 'oracle'})).json()['workspace']
                    self.assertEqual(saved['activeId'], 7)
                    self.assertEqual(saved['database'], 'oracle')
                    self.assertEqual(saved['queries'][1]['sql'], '')
                    self.assertTrue(saved['queries'][0]['pinned'])
                    self.assertNotIn('result', saved['queries'][0])
                    for invalid in ({**workspace, 'queries': []}, {**workspace, 'activeId': 9},
                                    {**workspace, 'database': 'bad'},
                                    {**workspace, 'queries': [{**workspace['queries'][0], 'pinned': 'yes'}]},
                                    {**workspace, 'queries': [{'id': 7, 'name': '大草稿', 'sql': '字' * 180000}]},
                                    {**workspace, 'queries': [workspace['queries'][0]] * 2}):
                        self.assertEqual((await client.post('/jxai/apijson/manager/r/12', json=invalid)).status_code, 400)
                    mysql_workspace = {**workspace, 'database': 'mysql', 'queries': [{'id': 1, 'name': '查询 1', 'sql': 'SELECT 2'}], 'activeId': 1}
                    self.assertEqual((await client.post('/jxai/apijson/manager/r/12', json=mysql_workspace)).status_code, 200)
                    self.assertEqual((await client.post('/jxai/apijson/manager/r/11', json={'database': 'oracle'})).json()['workspace'], saved)
                    self.assertEqual((await client.post('/jxai/apijson/manager/r/11', json={'database': 'mysql'})).json()['workspace']['queries'][0]['sql'], 'SELECT 2')
                    self.assertEqual((await client.post('/jxai/apijson/manager/r/11', json={'database': 'bad'})).status_code, 400)
                    self.assertEqual((await client.post('/jxai/apijson/manager/r/11', json={})).json()['database'], 'mysql')
                    with patch('models.manager.settings.load_setting', return_value={'workspace': saved}):
                        legacy = await client.post('/jxai/apijson/manager/r/11', json={})
                    self.assertEqual(legacy.json()['database'], 'oracle')
                    self.assertEqual(legacy.json()['workspace']['queries'][0]['sql'], 'SELECT 1 FROM dual;')
                with patch('views.database_workbench_view.approved_manager_user', return_value={'username': 'bob', 'status': 'approved', 'is_admin': True, 'allowed_menus': ['data-distribution:query']}):
                    self.assertIsNone((await client.post('/jxai/apijson/manager/r/11', json={'database': 'mysql'})).json()['workspace'])

        with TemporaryDirectory(prefix='jxai-workspace-qa.') as directory:
            path = Path(directory) / 'business.sqlite'
            with isolated_storage(database_path=path) as (_, redis):
                app.add_middleware(_AsyncResourceFixture, database_path=path, redis=redis)
                asyncio.run(check(redis))

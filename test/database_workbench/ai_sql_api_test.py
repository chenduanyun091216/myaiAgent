import asyncio
import unittest
from unittest.mock import patch

import httpx
from fastapi import FastAPI

from utils.openapi_manager import CONTRACTS as MANAGER_CONTRACTS
from views.database_workbench_view import database_workbench_router


class FakeIndex:
    def __init__(self):
        self.started = []
        self.invalidated = []
        self.refresh_requests = []
        self.refresh_result = 'accepted'

    def get_status(self, database):
        return {'status': 'missing', 'database': database, 'can_generate': False}

    def claim_build(self, database, force=False):
        return {'status': 'queued', 'database': database, 'can_generate': False}, 'lease', 3

    @staticmethod
    def _status_payload(value):
        return value

    def build_claimed(self, database, token, epoch):
        self.started.append((database, token, epoch))

    def invalidate(self, database, reason):
        self.invalidated.append((database, reason))
        return True

    def begin_refresh(self, database, reason):
        self.refresh_requests.append((database, reason))
        return self.refresh_result


class FakeAiSqlService:
    def __init__(self):
        self.index = FakeIndex()
        self.generated = []

    def generate(self, database, question, context_table=None):
        self.generated.append((database, question, context_table) if context_table else (database, question))
        return {'database': database, 'sql': 'SELECT 1', 'can_insert': True}


class AiSqlApiTest(unittest.TestCase):
    def setUp(self):
        self.app = FastAPI()
        self.app.include_router(database_workbench_router)
        self.service = FakeAiSqlService()

    def test_generate_route_requires_approved_manager_and_only_calls_generator(self):
        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url='http://test') as client:
                with patch('views.database_workbench_view.approved_manager_user', return_value=None), \
                     patch('views.database_workbench_view._ai_sql_service', side_effect=AssertionError('must not construct service')):
                    unauthorized = await client.post('/jxai/apijson/manager/r/15', json={'database': 'mysql', 'question': 'show orders'})
                    self.assertEqual(unauthorized.status_code, 401)

                with patch('views.database_workbench_view.approved_manager_user', return_value={'username': 'alice', 'status': 'approved', 'allowed_menus': ['data-distribution:query']}), \
                     patch('views.database_workbench_view._ai_sql_service', return_value=self.service):
                    response = await client.post('/jxai/apijson/manager/r/15', json={
                        'database': 'mysql', 'question': '查询订单', 'query_id': 4,
                    })
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json()['sql'], 'SELECT 1')
                    self.assertEqual(self.service.generated, [('mysql', '查询订单')])
                    response = await client.post('/jxai/apijson/manager/r/15', json={
                        'database': 'mysql', 'question': '各地市员工数统计', 'context_table': 'staff',
                    })
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(self.service.generated[-1], ('mysql', '各地市员工数统计', 'staff'))

        asyncio.run(check())

    def test_missing_index_is_built_in_background_after_authentication(self):
        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url='http://test') as client:
                with patch('views.database_workbench_view.approved_manager_user', return_value={'username': 'alice', 'status': 'approved', 'allowed_menus': ['data-distribution:query']}), \
                     patch('views.database_workbench_view._ai_sql_service', return_value=self.service):
                    response = await client.post('/jxai/apijson/manager/r/16/status', json={'database': 'oracle'})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json()['status'], 'queued')
                    self.assertEqual(self.service.index.started, [('oracle', 'lease', 3)])

        asyncio.run(check())

    def test_manual_refresh_invalidates_then_queues_background_build(self):
        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url='http://test') as client:
                with patch('views.database_workbench_view.approved_manager_user', return_value={'username': 'alice', 'status': 'approved', 'allowed_menus': ['data-distribution:query']}), \
                     patch('views.database_workbench_view._ai_sql_service', return_value=self.service):
                    response = await client.post('/jxai/apijson/manager/r/16/refresh', json={'database': 'mysql'})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(len(self.service.index.refresh_requests), 1)
                    self.assertEqual(self.service.index.started, [('mysql', 'lease', 3)])

        asyncio.run(check())

    def test_manual_refresh_returns_rate_limit_response(self):
        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url='http://test') as client:
                self.service.index.refresh_result = 'limited'
                with patch('views.database_workbench_view.approved_manager_user', return_value={'username': 'alice', 'status': 'approved', 'allowed_menus': ['data-distribution:query']}), \
                     patch('views.database_workbench_view._ai_sql_service', return_value=self.service):
                    response = await client.post('/jxai/apijson/manager/r/16/refresh', json={'database': 'mysql'})
                    self.assertEqual(response.status_code, 429)
                    self.assertEqual(response.json()['retry_after_seconds'], 30)

        asyncio.run(check())

    def test_openapi_documents_generate_status_and_refresh_routes(self):
        paths = self.app.openapi()['paths']
        for path in (
            '/jxai/apijson/manager/r/15',
            '/jxai/apijson/manager/r/16/status',
            '/jxai/apijson/manager/r/16/refresh',
        ):
            self.assertIn(path, paths)
            self.assertIn('application/json', paths[path]['post']['requestBody']['content'])

    def test_refresh_rate_limit_has_a_valid_manager_openapi_contract(self):
        contract = MANAGER_CONTRACTS[('post', '/jxai/apijson/manager/r/16/refresh')]
        self.assertIn('429', contract['responses'])
        self.assertEqual(contract['responses']['429']['description'], '请求过于频繁')


if __name__ == '__main__':
    unittest.main()

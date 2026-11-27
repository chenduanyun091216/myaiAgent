"""Verify integration history, counts and permissions without external services."""
import unittest
from datetime import timedelta
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, insert, select

from client.orm_client import ORMClient
from models.data_integration.entities import IntegrationStrategy
from models.scheduler.strategy_overview import record_strategy_run
from test.storage.support import isolated_storage
from views.scheduler_view import scheduler_manager_router


class StrategyOverviewTest(unittest.TestCase):
    def test_query_includes_each_run_and_respects_source_permissions(self):
        with isolated_storage() as (database, _):
            orm = ORMClient(database)
            with database.engine.connect() as connection:
                now = connection.scalar(select(func.current_timestamp()))
            integration_id = orm.execute_insert(insert(IntegrationStrategy).values(
                strategy_name='样例集成', created_by='owner', source_db='mysql', source_table='books',
                target_db='mysql', target_table='books', last_run_status='success',
                last_run_at=now, last_run_duration_ms=2000,
            ))
            legacy_id = orm.execute_insert(insert(IntegrationStrategy).values(
                strategy_name='升级前策略', created_by='owner', source_db='mysql', source_table='books',
                target_db='mysql', target_table='books_archive', last_run_status='failed',
                last_run_at=now, last_run_message='升级前失败',
            ))
            # Two recorded runs for one integration, plus one legacy result.
            record_strategy_run(orm, 'data_integration', integration_id, 'schedule', 'failed',
                                now, '写入失败', duration_ms=1000)
            record_strategy_run(orm, 'data_integration', integration_id, 'manual', 'success',
                                now + timedelta(seconds=1), '写入成功', duration_ms=2000)

            app = FastAPI()
            app.include_router(scheduler_manager_router)
            client = TestClient(app)
            prefix = '/myai/apijson/manager/scheduler'
            history = f'{prefix}/strategies/data_integration/{integration_id}/runs'
            user = {'username': 'reader', 'status': 'approved', 'allowed_menus': ['data:scheduler']}
            with patch('views.scheduler_view._current_user', return_value=user):
                assert client.post(history).status_code == 403
                assert client.post(f'{prefix}/tasks/query', json={'include_strategies': True}).json()['tasks'] == []

            authorized = {**user, 'allowed_menus': ['data:scheduler', 'data:integration']}
            with patch('views.scheduler_view._current_user', return_value=authorized):
                response = client.post(f'{prefix}/tasks/query', json={'include_strategies': True})
                self.assertEqual(response.status_code, 200)
                data = response.json()
                task = next(item for item in data['tasks'] if item['id'] == integration_id)
                self.assertEqual(task['today_total'], 2)
                self.assertEqual(task['today_failed'], 1)
                self.assertEqual(task['last_run_duration_ms'], 2000)
                self.assertEqual(data['summary']['today_total'], 3)
                self.assertEqual(data['summary']['today_failed'], 2)
                run, = client.post(history, json={'limit': 1, 'offset': 1}).json()['runs']
                self.assertEqual(run['message'], '写入失败')
                self.assertEqual(run['duration_ms'], 1000)
                legacy_path = f'{prefix}/strategies/data_integration/{legacy_id}/runs'
                legacy, = client.post(legacy_path).json()['runs']
                self.assertEqual((legacy['trigger_type'], legacy['message']), ('legacy', '升级前失败'))

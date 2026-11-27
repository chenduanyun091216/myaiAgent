"""Interrupted task recovery across scheduling and integration."""
import unittest
from datetime import timedelta

from sqlalchemy import func, insert, select

from client.orm_client import ORMClient
from models.scheduler.entities import SchedulerTask
from models.scheduler.service import SchedulerService
from models.data_integration.entities import IntegrationStrategy
from models.data_integration.service import DataIntegrationService
from test.storage.support import isolated_storage


DOMAINS = (
    (SchedulerService, SchedulerTask, {
        'task_name': 'recovery', 'task_type': 'sql', 'config_json': '{}',
        'schedule_type': 'interval', 'schedule_json': '{"interval_value": 1, "interval_unit": "minute"}',
    }),
    (DataIntegrationService, IntegrationStrategy, {
        'strategy_name': 'recovery', 'source_db': 'mysql', 'source_table': 'source',
        'target_db': 'mysql', 'target_table': 'target',
    }),
)


class TaskRecoveryTest(unittest.TestCase):
    @staticmethod
    def make_service(service_type, db):
        return service_type(mysql_client=object(), orm_client=db)

    @staticmethod
    def due_tasks(service):
        return service.list_due_tasks() if isinstance(service, SchedulerService) else service.list_due_strategies()

    @staticmethod
    def claim(service, task_id):
        return service._claim_task(task_id, require_due=True) if isinstance(service, SchedulerService) else service._claim_due_strategy(task_id)

    def test_candidates_include_stale_running_but_preserve_due_and_enabled_filters(self):
        for service_type, entity, fields in DOMAINS:
            with self.subTest(domain=entity.__tablename__), isolated_storage():
                db = ORMClient()
                with db.storage.engine.connect() as connection:
                    current = connection.scalar(select(func.current_timestamp()))
                due = current - timedelta(minutes=1)
                service = self.make_service(service_type, db)
                expected = []
                cases = (
                    ('running', 7, True, due, True),
                    ('running', 5, True, due, False),
                    ('running', 7, False, due, False),
                    ('running', 7, True, current + timedelta(days=1), False),
                    ('running', 7, True, None, True),
                    ('idle', 0, True, due, True),
                    ('failed', 0, True, due, True),
                )
                for status, hours, enabled, due_at, eligible in cases:
                    task_id = db.execute_insert(insert(entity).values(
                        **fields, created_by='alice', last_run_status=status,
                        updated_at=current - timedelta(hours=hours), enabled=int(enabled), next_run_at=due_at,
                    ))
                    self.assertGreater(task_id, 0)
                    if eligible:
                        expected.append(task_id)
                    else:
                        self.assertFalse(self.claim(service, task_id))
                self.assertEqual(sorted(task['id'] for task in self.due_tasks(service)), sorted(expected))

    def test_reclaim_refreshes_timestamp_and_rejects_second_worker(self):
        for service_type, entity, fields in DOMAINS:
            with self.subTest(domain=entity.__tablename__), isolated_storage():
                db = ORMClient()
                with db.storage.engine.connect() as connection:
                    current = connection.scalar(select(func.current_timestamp()))
                task_id = db.execute_insert(insert(entity).values(
                    **fields, created_by='alice', last_run_status='running', enabled=1,
                    updated_at=current - timedelta(days=1), next_run_at=current - timedelta(days=1),
                ))
                first = self.make_service(service_type, db)
                second = self.make_service(service_type, db)
                self.assertEqual([task['id'] for task in self.due_tasks(first)], [task_id])
                self.assertEqual([task['id'] for task in self.due_tasks(second)], [task_id])
                self.assertTrue(self.claim(first, task_id))
                self.assertFalse(self.claim(second, task_id))
                self.assertEqual(self.due_tasks(second), [])
                updated = db.execute_query(select(entity.updated_at).where(entity.id == task_id))[0]['updated_at']
                self.assertGreaterEqual(updated, current)


if __name__ == '__main__':
    unittest.main()

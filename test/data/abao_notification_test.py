"""Configured data strategy failures are queued for the creating user."""
import unittest
from unittest.mock import Mock

from sqlalchemy import select

from client.orm_client import ORMClient
from models.data_integration.service import DataIntegrationService
from models.wichat.entities import AbaoOutbox
from test.storage.support import isolated_storage


class DataAbaoNotificationTest(unittest.TestCase):

    def test_integration_failure_writes_owner_notification(self):
        with isolated_storage() as (database, _redis):
            service = DataIntegrationService(orm_client=ORMClient(database))
            service.get_strategy = lambda _strategy_id: {
                'id': 22, 'strategy_name': '每日集成', 'created_by': 'alice', 'source_db': 'mysql',
                'source_table': 'source', 'target_db': 'oracle', 'target_table': 'target',
                'enabled': 1, 'schedule_type': 'polling', 'poll_interval_minutes': 30,
            }
            service.integrate = Mock(side_effect=RuntimeError('private failure detail'))

            result = service.run_strategy(22)

            self.assertEqual('failed', result['status'])
            with database.transaction() as session:
                event = session.scalar(select(AbaoOutbox))
            self.assertEqual('alice', event.username)
            self.assertEqual('scheduler_failed', event.event_type)
            self.assertNotIn('private failure detail', event.payload_json)


if __name__ == '__main__':
    unittest.main()

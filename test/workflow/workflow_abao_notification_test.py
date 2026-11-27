import json
import unittest
from datetime import datetime

from sqlalchemy import select

from client.orm_client import ORMClient
from models.wichat.entities import AbaoOutbox
from models.workflow.entities import Workflow, WorkflowRun
from models.workflow.service import WorkflowService
from test.storage.support import isolated_storage


class WorkflowAbaoNotificationTest(unittest.TestCase):
    def test_failure_writes_safe_owner_notification_in_same_transaction(self):
        with isolated_storage() as (database, _redis):
            with database.transaction() as session:
                session.add(Workflow(id=7, name='每周报表', definition_json='{}', created_by='alice'))
                session.add(WorkflowRun(run_id='failed-run', workflow_id=7, status='running',
                    input_json='{}', created_by='alice', worker_id='worker-1'))
            service = WorkflowService(ORMClient(database))
            self.assertEqual(1, service._update_run('failed-run', 'failed', worker_id='worker-1',
                error_text='password=private-value', finished_at=datetime.now()))
            with database.transaction() as session:
                events = session.scalars(select(AbaoOutbox)).all()
            self.assertEqual(1, len(events))
            self.assertEqual('alice', events[0].username)
            self.assertEqual('workflow_failed', events[0].event_type)
            payload = json.loads(events[0].payload_json)
            self.assertEqual('工作流执行失败，请打开经纬工作流查看运行详情。', payload['reason'])
            self.assertNotIn('private-value', events[0].payload_json)

    def test_scheduler_owned_workflow_does_not_duplicate_parent_alert(self):
        with isolated_storage() as (database, _redis):
            with database.transaction() as session:
                session.add(Workflow(id=7, name='调度流程', definition_json='{}', created_by='scheduler'))
                session.add(WorkflowRun(run_id='child-run', workflow_id=7, status='running',
                    input_json='{}', created_by='scheduler', worker_id='worker-1'))
            service = WorkflowService(ORMClient(database))
            service._update_run('child-run', 'failed', worker_id='worker-1', error_text='child failed')
            with database.transaction() as session:
                self.assertEqual([], session.scalars(select(AbaoOutbox)).all())


if __name__ == '__main__':
    unittest.main()

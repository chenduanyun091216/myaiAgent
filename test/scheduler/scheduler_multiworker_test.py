import os
import unittest
from datetime import datetime
from unittest.mock import Mock, patch

from sqlalchemy import insert, select, update
from sqlalchemy.exc import IntegrityError

from client.orm_client import ORMClient
from models.scheduler.entities import SchedulerRun, SchedulerTask
from models.scheduler.service import SchedulerService
from test.storage.support import isolated_storage


class SchedulerMultiworkerTest(unittest.TestCase):
    @staticmethod
    def _service(database):
        return SchedulerService(mysql_client=Mock(), oracle_client=Mock(),
                                orm_client=ORMClient(database))

    @staticmethod
    def _task(database):
        with database.transaction() as session:
            result = session.execute(insert(SchedulerTask).values(
                task_name='qa', task_type='sql', config_json='{}',
                schedule_type='interval', schedule_json='{"interval_value":5,"interval_unit":"minute"}',
                enabled=1, next_run_at=datetime(2020, 1, 1),
                last_run_status='idle', created_by='qa'))
            return result.inserted_primary_key[0]

    def test_web_submits_and_job_exclusively_executes(self):
        with isolated_storage() as (database, _redis), \
                patch.dict(os.environ, {'JXAI_PROCESS_ROLE': 'web'}):
            task_id = self._task(database)
            web = self._service(database)
            run_id = web.run_task_now(task_id, 'qa')
            with database.transaction() as session:
                row = session.get(SchedulerRun, run_id)
                self.assertEqual((row.status, row.job_state), ('running', 'queued'))
            job = self._service(database)
            claimed = job.claim_queued_run('job-a')
            self.assertEqual(claimed[:3], (task_id, run_id, 'manual'))
            self.assertIsNone(self._service(database).claim_queued_run('job-b'))
            with patch.object(job, '_execute', return_value=('完成', {})) as execute:
                result = job.execute_run(*claimed)
            self.assertTrue(result['success'])
            execute.assert_called_once()
            with database.transaction() as session:
                self.assertEqual(session.get(SchedulerRun, run_id).job_state, 'completed')
                self.assertEqual(session.get(SchedulerTask, task_id).last_run_status, 'success')

    def test_lost_job_cannot_write_back_and_is_not_replayed(self):
        with isolated_storage() as (database, _redis), \
                patch.dict(os.environ, {'JXAI_PROCESS_ROLE': 'web'}):
            task_id = self._task(database)
            run_id = self._service(database).run_task_now(task_id, 'qa')
            old_job = self._service(database)
            claimed = old_job.claim_queued_run('job-old')
            with database.transaction() as session:
                session.execute(update(SchedulerRun).where(SchedulerRun.id == run_id)
                                .values(lease_until=datetime(2020, 1, 1)))
            self._service(database).recover_abandoned_runs('job-new')
            with patch.object(old_job, '_execute') as execute:
                result = old_job.execute_run(*claimed)
            self.assertFalse(result['success'])
            execute.assert_not_called()
            with database.transaction() as session:
                row = session.get(SchedulerRun, run_id)
                self.assertEqual((row.status, row.job_state), ('failed', 'failed'))

    def test_live_other_job_is_not_recovered_before_lease_expiry(self):
        with isolated_storage() as (database, _redis), \
                patch.dict(os.environ, {'JXAI_PROCESS_ROLE': 'web'}):
            task_id = self._task(database)
            run_id = self._service(database).run_task_now(task_id, 'qa')
            self._service(database).claim_queued_run('job-live')
            self._service(database).recover_abandoned_runs('job-new')
            with database.transaction() as session:
                self.assertEqual(session.get(SchedulerRun, run_id).job_state, 'running')

    def test_failed_run_record_creation_rolls_back_task_claim(self):
        with isolated_storage() as (database, _redis), \
                patch.dict(os.environ, {'JXAI_PROCESS_ROLE': 'web'}):
            task_id = self._task(database)
            service = self._service(database)
            with patch.object(service, '_create_run', side_effect=RuntimeError('write failed')):
                with self.assertRaisesRegex(RuntimeError, 'write failed'):
                    service.run_task_now(task_id, 'qa')
            with database.transaction() as session:
                self.assertEqual(session.get(SchedulerTask, task_id).last_run_status, 'idle')
                self.assertEqual(session.scalar(select(SchedulerRun.id).limit(1)), None)

    def test_same_scheduled_trigger_has_database_unique_key(self):
        with isolated_storage() as (database, _redis), \
                patch.dict(os.environ, {'JXAI_PROCESS_ROLE': 'scheduler'}):
            task_id = self._task(database)
            self.assertEqual(self._service(database).dispatch_due_tasks(), 1)
            with database.transaction() as session:
                run = session.scalar(select(SchedulerRun))
                self.assertIsNotNone(run.scheduled_at)
                scheduled_at = run.scheduled_at
            with self.assertRaises(IntegrityError), database.transaction() as session:
                session.execute(insert(SchedulerRun).values(
                    task_id=task_id, task_name='qa', task_type='sql',
                    trigger_type='schedule', status='running',
                    started_at=datetime.now(), triggered_by='qa',
                    scheduled_at=scheduled_at))


if __name__ == '__main__':
    unittest.main()

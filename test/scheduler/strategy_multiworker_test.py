import os
import unittest
from datetime import datetime
from unittest.mock import Mock, patch

from sqlalchemy import insert, select, update

from client.orm_client import ORMClient
from models.data_integration.entities import IntegrationStrategy
from models.data_integration.service import DataIntegrationService
from models.scheduler.strategy_queue import StrategyJob, claim_next, enqueue, running_jobs
from test.storage.support import isolated_storage


class StrategyMultiworkerTest(unittest.TestCase):

    def test_interrupted_manual_web_run_can_be_recovered_without_replay(self):
        from models.scheduler.strategy_queue import run_manual
        from runtime.background_main import _fail_strategy_job

        with isolated_storage() as (database, _redis), patch.dict(os.environ, {'MYAI_PROCESS_ROLE': 'web'}):
            with database.transaction() as session:
                strategy_id = session.execute(insert(IntegrationStrategy).values(
                    strategy_name='manual', created_by='qa', source_db='mysql', source_table='src',
                    target_db='mysql', target_table='dest')).inserted_primary_key[0]
            service = DataIntegrationService(orm_client=ORMClient(database))
            with patch.object(service, 'run_strategy', side_effect=SystemExit), self.assertRaises(SystemExit):
                run_manual(service, 'integration', strategy_id)
            self.assertIsNone(run_manual(service, 'integration', strategy_id))
            with database.transaction() as session:
                session.execute(update(StrategyJob).values(lease_until=datetime(2020, 1, 1)))
            job, = running_jobs('replacement')
            _fail_strategy_job(job, '执行中断', expired=True)
            self.assertEqual(service.get_strategy(strategy_id)['last_run_status'], 'failed')
            self.assertIsNone(claim_next('replacement'))
            self.assertTrue(service._claim_manual_strategy(strategy_id))

    def test_claim_execute_and_fence_integration(self):
        with isolated_storage() as (database, _redis), \
                patch.dict(os.environ, {'MYAI_PROCESS_ROLE': 'scheduler'}):
            for kind, model, service_type, fields in (
                ('integration', IntegrationStrategy, DataIntegrationService, {
                    'source_db': 'mysql', 'source_table': 'source',
                    'target_db': 'mysql', 'target_table': 'target'}),
            ):
                with database.transaction() as session:
                    strategy_id = session.execute(insert(model).values(
                        strategy_name=kind, created_by='qa', enabled=1,
                        next_run_at=datetime(2020, 1, 1), **fields)).inserted_primary_key[0]
                service = service_type(mysql_client=Mock(),
                                       orm_client=ORMClient(database))
                with service.orm.transaction():
                    self.assertTrue(service._claim_due_strategy(strategy_id))
                    job_id = enqueue(service.orm, kind, strategy_id)
                self.assertFalse(service._claim_due_strategy(strategy_id))
                claimed = claim_next('job-a')
                self.assertEqual(claimed[:3], (job_id, kind, strategy_id))
                self.assertIsNone(claim_next('job-b'))
                result = {'success': True, 'message': '完成', 'selected_rows': 1,
                          'written_rows': 1, 'deleted_rows': 0, 'failed_rows': 0}
                with patch('models.data_integration.business.integration_owner', return_value={'username': 'qa'}), \
                        patch('models.data_integration.business.execute_integration', return_value=result) as execute:
                    actual = service.run_strategy(strategy_id, (job_id, claimed[3]))
                self.assertTrue(actual['success'])
                execute.assert_called_once()
                with database.transaction() as session:
                    self.assertEqual(session.get(StrategyJob, job_id).status, 'completed')
                    self.assertEqual(session.get(model, strategy_id).last_run_status, 'success')
                with patch('models.data_integration.business.execute_integration') as stale_execute:
                    stale = service.run_strategy(strategy_id, (job_id, claimed[3]))
                self.assertFalse(stale['success'])
                stale_execute.assert_not_called()

    def test_recovery_marks_failed_without_replay(self):
        from runtime.background_main import _fail_strategy_job

        with isolated_storage() as (database, _redis):
            with database.transaction() as session:
                strategy_id = session.execute(insert(IntegrationStrategy).values(
                    strategy_name='qa', source_db='mysql', source_table='source',
                    target_db='mysql', target_table='target', created_by='qa',
                    last_run_status='running', last_run_duration_ms=3000)).inserted_primary_key[0]
            service = DataIntegrationService(orm_client=ORMClient(database))
            with service.orm.transaction():
                job_id = enqueue(service.orm, 'integration', strategy_id)
            claimed = claim_next('job-old')
            with database.transaction() as session:
                session.execute(update(StrategyJob).where(StrategyJob.id == job_id)
                                .values(lease_until=datetime(2020, 1, 1)))
            self.assertEqual(running_jobs('job-new'), [claimed])
            _fail_strategy_job(claimed, '工作进程重启', expired=True)
            self.assertIsNone(claim_next('job-new'))
            with database.transaction() as session:
                self.assertEqual(session.get(StrategyJob, job_id).status, 'failed')
                strategy = session.get(IntegrationStrategy, strategy_id)
                self.assertEqual(strategy.last_run_status, 'failed')
                self.assertIsNone(strategy.last_run_duration_ms)

    def test_live_other_job_is_not_listed_for_recovery(self):
        with isolated_storage() as (database, _redis):
            service = DataIntegrationService(orm_client=ORMClient(database))
            with service.orm.transaction():
                job_id = enqueue(service.orm, 'integration', 123)
            claim_next('job-live')
            self.assertEqual(running_jobs('job-new'), [])


if __name__ == '__main__':
    unittest.main()

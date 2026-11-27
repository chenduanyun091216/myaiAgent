import asyncio
import os
import unittest
from unittest.mock import Mock, patch

from models.database_workbench import ai_sql_queue
from test.storage.support import isolated_storage
from views.database_workbench_view import _submit_ai_sql_build
from runtime.background_main import run_ai_sql_builds


class AiSqlMultiworkerTest(unittest.TestCase):
    def test_claim_is_durable_and_exclusive(self):
        with isolated_storage() as (database, _redis):
            ai_sql_queue.enqueue('mysql', 'token1', 3)
            self.assertEqual(ai_sql_queue.claim_next('job-a'), ('mysql', 'token1', 3))
            self.assertIsNone(ai_sql_queue.claim_next('job-b'))
            ai_sql_queue.finish('token1', 'job-b', 'completed')
            ai_sql_queue.fail_previous_owner('job-b')
            ai_sql_queue.finish('token1', 'job-a', 'completed')
            self.assertIsNone(ai_sql_queue.claim_next('job-b'))
            with database.transaction() as session:
                self.assertEqual(session.get(ai_sql_queue.AiSqlBuildTask, 'token1').status, 'failed')

    def test_web_request_submits_job_without_local_background_task(self):
        service = Mock()
        tasks = Mock()
        with patch.dict(os.environ, {'JXAI_PROCESS_ROLE': 'web'}), \
                patch.object(ai_sql_queue, 'aenqueue') as enqueue:
            self.assertTrue(asyncio.run(_submit_ai_sql_build(service, 'mysql', 'token1', 3, tasks)))
            enqueue.assert_called_once_with('mysql', 'token1', 3)
            tasks.add_task.assert_not_called()

    def test_failed_submission_releases_claim(self):
        service = Mock()
        with patch.dict(os.environ, {'JXAI_PROCESS_ROLE': 'web'}), \
                patch.object(ai_sql_queue, 'aenqueue', side_effect=RuntimeError('database unavailable')):
            self.assertFalse(asyncio.run(_submit_ai_sql_build(service, 'mysql', 'token1', 3, Mock())))
            service.index.abandon_claim.assert_called_once_with('mysql', 'token1')

    def test_job_process_executes_claimed_build(self):
        async def exercise():
            stopping = asyncio.Event()
            index = Mock()
            index.build_claimed.side_effect = lambda *_args: stopping.set()
            index.get_status.return_value = {'status': 'ready'}
            index._redis.return_value.get.return_value = '3'
            index._keys.return_value = {'epoch': 'epoch-key'}
            with patch('models.database_workbench.ai_sql_index.AiSqlSchemaIndex', return_value=index), \
                    patch.object(ai_sql_queue, 'fail_previous_owner'), \
                    patch.object(ai_sql_queue, 'prune_expired'), \
                    patch.object(ai_sql_queue, 'claim_next', return_value=('mysql', 'token1', 3)), \
                    patch.object(ai_sql_queue, 'finish') as finish:
                await run_ai_sql_builds(stopping)
                index.build_claimed.assert_called_once_with('mysql', 'token1', 3)
                self.assertEqual(finish.call_args.args[0], 'token1')
                self.assertEqual(finish.call_args.args[2], 'completed')

        asyncio.run(exercise())


if __name__ == '__main__':
    unittest.main()

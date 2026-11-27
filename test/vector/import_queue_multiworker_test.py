import unittest
from datetime import datetime, timedelta

from models.vector import import_queue
from test.storage.support import isolated_storage


class ImportQueueMultiworkerTest(unittest.TestCase):
    def test_task_survives_submission_and_only_one_worker_claims_it(self):
        with isolated_storage() as (database, _redis):
            task = {'status': 'queued', 'filename': 'a.txt', 'file_id': 'f1',
                    'collection_name': 'default'}
            import_queue.create_task('task1', task, 500, 50)
            self.assertEqual(import_queue.get_task('task1'), task)
            claimed = import_queue.claim_next('worker-a')
            self.assertEqual(claimed, ('task1', task, 500, 50))
            self.assertIsNone(import_queue.claim_next('worker-b'))
            import_queue.update_task('task1', status='completed', imported=2)
            self.assertEqual(import_queue.get_task('task1')['imported'], 2)
            with database.transaction() as session:
                row = session.get(import_queue.VectorImportTask, 'task1')
                row.updated_at = datetime.now() - timedelta(days=8)
            import_queue.prune_expired()
            with database.transaction() as session:
                self.assertIsNone(session.get(import_queue.VectorImportTask, 'task1'))

    def test_failed_task_can_be_manually_requeued_with_same_source(self):
        with isolated_storage() as (_database, _redis):
            task = {'status': 'queued', 'filename': 'a.txt', 'file_id': 'f1',
                    'collection_name': 'default', 'processed': 0, 'imported': 0,
                    'skipped': 0, 'error': None}
            import_queue.create_task('retry1', task, 500, 50)
            import_queue.claim_next('worker-old')
            import_queue.update_task('retry1', status='failed', processed=1,
                                     imported=1, error='数据库写入失败')
            self.assertTrue(import_queue.requeue_failed('retry1'))
            queued = import_queue.get_task('retry1')
            self.assertEqual((queued['status'], queued['processed'], queued['imported'],
                              queued['error']), ('queued', 0, 0, None))
            claimed = import_queue.claim_next('worker-new')
            self.assertEqual(claimed[0], 'retry1')
            self.assertFalse(import_queue.requeue_failed('retry1'))


if __name__ == '__main__':
    unittest.main()

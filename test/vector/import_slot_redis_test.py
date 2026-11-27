"""Opt-in multi-process check for vector import slot ownership on isolated Redis."""
import multiprocessing
import os
import unittest
from unittest.mock import patch

from client import redis_client
from config import config
from models.vector import import_runtime


def _claim_import_slot(port, task_id, barrier, result_queue):
    config.REDIS_HOST = '127.0.0.1'
    config.REDIS_PORT = port
    config.REDIS_PASSWORD = ''
    config.REDIS_DB = 0
    redis_client._redis_instance = None
    redis_client._redis_failure_until = 0
    import_runtime._import_task_timeout = lambda: 30
    barrier.wait(timeout=10)
    result_queue.put((task_id, import_runtime._acquire_import_slot(task_id)))


@unittest.skipUnless(os.environ.get('JXAI_TEST_IMPORT_REDIS_PORT'), 'requires dedicated isolated Redis port')
class ImportSlotRedisTest(unittest.TestCase):
    def test_only_one_process_claims_and_stale_owner_cannot_release(self):
        port = int(os.environ['JXAI_TEST_IMPORT_REDIS_PORT'])
        context = multiprocessing.get_context('spawn')
        barrier = context.Barrier(2)
        task_ids = ('redis-qa-a', 'redis-qa-b')
        with patch.object(config, 'REDIS_HOST', '127.0.0.1'), \
                patch.object(config, 'REDIS_PORT', port), \
                patch.object(config, 'REDIS_PASSWORD', ''), \
                patch.object(config, 'REDIS_DB', 0), \
                patch.object(redis_client, '_redis_instance', None), \
                patch.object(redis_client, '_redis_failure_until', 0):
            client = redis_client.get_redis(required=True)
            client.delete(import_runtime._IMPORT_SLOT_KEY)
            try:
                result_queue = context.Queue()
                workers = [context.Process(
                    target=_claim_import_slot,
                    args=(port, task_id, barrier, result_queue),
                ) for task_id in task_ids]
                for worker in workers:
                    worker.start()
                for worker in workers:
                    worker.join(15)
                    self.assertFalse(worker.is_alive(), 'worker did not finish')
                    self.assertEqual(worker.exitcode, 0)
                claims_by_task = dict(result_queue.get(timeout=2) for _ in workers)
                result_queue.close()
                claims = list(claims_by_task.values())
                self.assertEqual(sorted(claims), [False, True])
                owner = client.get(import_runtime._IMPORT_SLOT_KEY)
                self.assertIn(owner, task_ids)

                other = task_ids[1] if owner == task_ids[0] else task_ids[0]
                import_runtime._release_import_slot(other)
                self.assertEqual(client.get(import_runtime._IMPORT_SLOT_KEY), owner)

                import_runtime._release_import_slot(owner)
                self.assertIsNone(client.get(import_runtime._IMPORT_SLOT_KEY))
            finally:
                client.delete(import_runtime._IMPORT_SLOT_KEY)
                client.close()


if __name__ == '__main__':
    unittest.main()

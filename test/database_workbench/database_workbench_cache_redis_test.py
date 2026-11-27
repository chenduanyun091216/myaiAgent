"""Real Redis checks use only a newly created, disposable Unix-socket instance."""
import json
import multiprocessing
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import redis

from models.database_workbench.metadata_cache import MetadataCache, MetadataRefreshBusy
from models.database_workbench.service import DatabaseWorkbenchError
from test.database_workbench.database_workbench_cache_test import Source
from test.storage.network_guard import allow_unix_socket, network_guard


def read_in_worker(socket, output):
    class NoDatabase:
        def get_object(self, *args):
            raise AssertionError('A second worker must reuse Redis')
    cache = MetadataCache(NoDatabase(), redis.Redis(unix_socket_path=socket, decode_responses=True))
    with network_guard(), allow_unix_socket(socket):
        output.put(cache.get_object('mysql', 'staff', 'TABLE'))


@unittest.skipUnless(shutil.which('redis-server'), 'redis-server not installed')
class MetadataRedisTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory(prefix='dbw-redis-qa-', dir='/private/tmp')
        cls.socket = str(Path(cls.directory.name) / 'redis.sock')
        cls.enterClassContext(allow_unix_socket(cls.socket))
        cls.addClassCleanup(cls.directory.cleanup)
        cls.process = subprocess.Popen([
            shutil.which('redis-server'), '--port', '0', '--unixsocket', cls.socket,
            '--save', '', '--appendonly', 'no', '--dir', cls.directory.name,
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.addClassCleanup(cls._close_redis)
        cls.redis = redis.Redis(unix_socket_path=cls.socket, decode_responses=True)
        for _ in range(100):
            if cls.process.poll() is not None:
                raise RuntimeError(f'isolated Redis exited with status {cls.process.returncode}')
            if not Path(cls.socket).exists():
                time.sleep(0.02)
                continue
            try:
                if cls.redis.ping():
                    return
            except redis.RedisError:
                time.sleep(0.02)
        raise RuntimeError('isolated Redis did not start')

    @classmethod
    def _close_redis(cls):
        cls.redis.close()
        cls.process.terminate()
        cls.process.wait(timeout=5)

    def setUp(self):
        self.source = Source()
        self.cache = MetadataCache(self.source, self.redis)
        self.redis.delete(self.cache._key('mysql'), self.cache._key('mysql') + ':lock')
        self.redis.delete(self.cache._key('oracle'), self.cache._key('oracle') + ':lock')

    def test_separate_worker_reads_snapshot_without_database(self):
        self.cache.list_objects('mysql', refresh=True)
        self.cache.get_object('mysql', 'staff', 'TABLE')
        context = multiprocessing.get_context('spawn')
        output = context.Queue()
        process = context.Process(target=read_in_worker, args=(self.socket, output))
        process.start()
        try:
            result = output.get(timeout=15)
            process.join(timeout=5)
            self.assertEqual(process.exitcode, 0)
            self.assertEqual(result['ddl'], 'CREATE staff')
            self.assertEqual(result['_metadata_cache']['source'], 'redis')
        finally:
            if process.is_alive():
                process.terminate()
                process.join(timeout=5)
            output.close()

    def test_expired_owner_cannot_publish_or_release_new_owner_lock(self):
        key = self.cache._key('mysql')
        first = self.cache._claim('mysql')
        self.redis.set(first[0], 'new-owner', ex=30)
        with self.assertRaisesRegex(DatabaseWorkbenchError, '租约'):
            self.cache._publish('mysql', {'objects': {}, 'details': {}}, first)
        self.cache._release(first)
        self.assertEqual(self.redis.get(first[0]), 'new-owner')
        self.assertIsNone(self.redis.get(key))

    def test_concurrent_refresh_keeps_readers_on_old_snapshot(self):
        self.cache.list_objects('mysql', refresh=True)
        self.cache.get_object('mysql', 'staff', 'TABLE')
        lock = self.cache._claim('mysql')
        try:
            self.assertEqual(self.cache.get_object('mysql', 'staff', 'TABLE')['_metadata_cache']['source'], 'redis')
            with self.assertRaises(MetadataRefreshBusy):
                MetadataCache(self.source, self.redis).list_objects('mysql', refresh=True)
        finally:
            self.cache._release(lock)

    def test_failure_keeps_bytes_and_next_refresh_removes_deleted_objects(self):
        self.cache.list_objects('mysql', refresh=True)
        self.cache.get_object('mysql', 'staff', 'TABLE')
        key = self.cache._key('mysql')
        original = self.redis.get(key)
        self.source.fail_list = True
        with self.assertRaises(DatabaseWorkbenchError):
            self.cache.list_objects('mysql', refresh=True)
        self.assertEqual(self.redis.get(key), original)
        self.source.fail_list = False
        self.source.names = ['staff']
        self.cache.list_objects('mysql', refresh=True)
        self.assertEqual(json.loads(self.redis.get(key))['details'], {})
        self.assertIsNone(self.redis.get(key + ':lock'))

    def test_list_cache_miss_is_stored_then_detail_is_filled(self):
        self.cache.list_objects('mysql')
        self.assertEqual(self.source.calls, ['list'])
        self.cache.get_object('mysql', 'staff', 'TABLE')
        count = len(self.source.calls)
        self.cache.get_object('mysql', 'staff', 'TABLE')
        self.assertEqual(len(self.source.calls), count)

    def test_startup_reuses_snapshot_completed_by_another_worker(self):
        started = time.time()
        self.cache.list_objects('mysql', refresh=True)
        self.source.calls.clear()
        self.cache._refresh('mysql', startup_since=started)
        self.assertEqual(self.source.calls, [])

    def test_startup_warmup_loads_only_object_names(self):
        source = Source()
        cache = MetadataCache(source, self.redis)
        self.redis.delete(cache._key('oracle'), cache._key('oracle') + ':lock')
        cache._refresh('oracle', startup_since=time.time())
        self.assertEqual(source.calls, ['list'])
        self.assertEqual(json.loads(self.redis.get(cache._key('oracle')))['details'], {})

    def test_oracle_table_properties_and_ddl_are_reused_by_another_worker(self):
        self.cache.list_objects('oracle', refresh=True)
        self.cache.get_object('oracle', 'STAFF', 'TABLE', include_properties=False)
        self.cache.get_oracle_table_properties('oracle', 'STAFF')
        self.cache.get_object_ddl('oracle', 'STAFF', 'TABLE')

        class NoDatabase:
            def get_oracle_table_properties(self, *args):
                raise AssertionError('cached Oracle properties should be returned')

            def get_object_ddl(self, *args, **kwargs):
                raise AssertionError('cached Oracle DDL should be returned')

        second_worker = MetadataCache(NoDatabase(), self.redis)
        properties = second_worker.get_oracle_table_properties('oracle', 'STAFF')
        ddl = second_worker.get_object_ddl('oracle', 'STAFF', 'TABLE')

        self.assertEqual(properties['_metadata_cache']['source'], 'redis')
        self.assertEqual(ddl['_metadata_cache']['source'], 'redis')


if __name__ == '__main__':
    unittest.main()

"""Own disposable Redis only; never connects to the application's Redis."""
import multiprocessing
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import redis

from models.manager.summary_cache import cached_summary, invalidate_summaries
from test.storage.network_guard import allow_unix_socket, network_guard


def read_shared(socket, queue):
    connection = redis.Redis(unix_socket_path=socket, decode_responses=True)
    def loader():
        connection.incr('qa-loads')
        time.sleep(0.1)
        return {'count': 7}
    with network_guard(), allow_unix_socket(socket), patch('models.manager.summary_cache.get_redis', return_value=connection):
        queue.put(cached_summary('parallel', 10, loader))


@unittest.skipUnless(shutil.which('redis-server'), 'redis-server unavailable')
class RedisSummaryCacheTest(unittest.TestCase):
    def test_two_processes_share_cache_and_invalidation(self):
        with tempfile.TemporaryDirectory(prefix='manager-cache-qa.') as directory:
            socket = str(Path(directory, 'redis.sock'))
            self.enterContext(allow_unix_socket(socket))
            server = subprocess.Popen(['redis-server', '--port', '0', '--unixsocket', socket,
                '--save', '', '--appendonly', 'no', '--dir', directory], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            processes = []
            try:
                connection = redis.Redis(unix_socket_path=socket, decode_responses=True)
                for _ in range(100):
                    if server.poll() is not None:
                        self.fail(f'isolated Redis exited with status {server.returncode}')
                    if not Path(socket).exists():
                        time.sleep(0.02)
                        continue
                    try:
                        if connection.ping(): break
                    except redis.ConnectionError:
                        time.sleep(0.02)
                else:
                    self.fail('isolated Redis did not start')
                context = multiprocessing.get_context('spawn')
                queue = context.Queue()
                processes = [context.Process(target=read_shared, args=(socket, queue)) for _ in range(2)]
                for process in processes: process.start()
                self.assertEqual([queue.get(timeout=15) for _ in processes], [{'count':7}, {'count':7}])
                for process in processes:
                    process.join(15)
                    self.assertEqual(process.exitcode, 0)
                self.assertEqual(connection.get('qa-loads'), '1')
                with patch('models.manager.summary_cache.get_redis', return_value=connection):
                    invalidate_summaries()
                    self.assertEqual(cached_summary('parallel', 1, lambda: {'count':8}), {'count':8})
                    self.assertEqual(cached_summary('parallel', 1, lambda: {'count':9}), {'count':8})
                    time.sleep(1.05)
                    self.assertEqual(cached_summary('parallel', 1, lambda: {'count':9}), {'count':9})
                queue.close()
                queue.join_thread()
            finally:
                for process in processes:
                    if process.is_alive(): process.terminate(); process.join(5)
                server.terminate()
                server.wait(timeout=5)

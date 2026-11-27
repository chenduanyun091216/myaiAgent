import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from utils import runtime_metrics as metrics


class RuntimeMetricsTest(unittest.TestCase):
    def test_cgroup_v2_cache_and_unlimited(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, value in {'cpu.stat': 'usage_usec 2500000\n', 'memory.current': '1000',
                                'memory.max': 'max', 'memory.stat': 'inactive_file 200\n'}.items():
                (root / name).write_text(value)
            data = metrics._read_cgroup(root, 2)
            self.assertEqual(data['cpu_seconds'], 2.5)
            self.assertEqual(data['memory_bytes'], 800)
            self.assertIsNone(data['memory_limit_bytes'])

    def test_cgroup_v1(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'cpuacct.usage').write_text('3000000000')
            (root / 'memory.usage_in_bytes').write_text('900')
            (root / 'memory.limit_in_bytes').write_text('2000')
            (root / 'memory.stat').write_text('total_inactive_file 100\n')
            data = metrics._read_cgroup(root, 1, root)
            self.assertEqual(data['cpu_seconds'], 3)
            self.assertEqual(data['memory_bytes'], 800)
            self.assertEqual(data['memory_limit_bytes'], 2000)

    def test_process_tree_excludes_unrelated(self):
        rows = '10 1 100 00:02 python\n11 10 200 01:00 python\n12 1 999 00:03 other\n'
        with patch.object(metrics.os, 'getpid', return_value=10), patch.object(metrics.subprocess, 'check_output', return_value=rows):
            data = metrics._read_processes()
        self.assertEqual(data['memory_bytes'], 300 * 1024)
        self.assertEqual(data['cpu_seconds'], 62)

    def test_failure_does_not_break_logs(self):
        with patch.object(metrics, '_collect', side_effect=PermissionError):
            self.assertEqual(metrics.read_runtime_metrics(), {'available': False})

    def test_namespaced_cgroup_mount(self):
        contents = {'/proc/self/cgroup': '0::/\n',
                    '/proc/self/mountinfo': '1 0 0:1 /docker/example /sys/fs/cgroup rw - cgroup2 cgroup rw\n'}
        with patch.object(Path, 'read_text', lambda path: contents[str(path)]):
            self.assertEqual(metrics._cgroup_roots(), {'': Path('/sys/fs/cgroup')})

    def test_nested_cgroup_mount(self):
        contents = {'/proc/self/cgroup': '0::/docker/example/worker\n',
                    '/proc/self/mountinfo': '1 0 0:1 /docker/example /sys/fs/cgroup rw - cgroup2 cgroup rw\n'}
        with patch.object(Path, 'read_text', lambda path: contents[str(path)]):
            self.assertEqual(metrics._cgroup_roots(), {'': Path('/sys/fs/cgroup/worker')})

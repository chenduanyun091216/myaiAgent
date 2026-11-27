import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import textwrap
import unittest


class CrashLoggingTest(unittest.TestCase):
    @unittest.skipUnless(os.name == 'posix', 'Deployment uses POSIX signals and resource limits')
    def test_docker_setting_dumps_all_python_threads_on_sigsegv(self):
        dockerfile = Path(__file__).resolve().parents[2] / 'dockerfile'
        setting = re.search(r'^\s*PYTHONFAULTHANDLER=(\S+)', dockerfile.read_text(), re.MULTILINE)
        self.assertIsNotNone(setting, 'Docker must enable crash tracebacks at interpreter startup')
        env = os.environ.copy()
        env['PYTHONFAULTHANDLER'] = setting.group(1)
        script = textwrap.dedent('''
            import os
            import resource
            import signal
            import threading

            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
            ready = threading.Event()
            stop = threading.Event()

            def waiting_for_work():
                ready.set()
                stop.wait()

            def trigger_native_crash():
                os.kill(os.getpid(), signal.SIGSEGV)

            threading.Thread(target=waiting_for_work, daemon=True).start()
            ready.wait()
            trigger_native_crash()
        ''')
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, '-c', script], cwd=directory, env=env,
                capture_output=True, text=True, timeout=15,
            )
            self.assertEqual(list(Path(directory).glob('core*')), [])
        self.assertEqual(result.returncode, -signal.SIGSEGV, result.stderr)
        self.assertIn('Fatal Python error: Segmentation fault', result.stderr)
        self.assertIn('trigger_native_crash', result.stderr)
        self.assertIn('waiting_for_work', result.stderr)


if __name__ == '__main__':
    unittest.main()

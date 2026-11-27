import unittest
import os
import tempfile
from io import BytesIO, StringIO
from unittest.mock import patch

from runtime import container_main


class ContainerEntryTest(unittest.TestCase):
    def test_multiworker_starts_background_roles_as_modules(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(container_main.config, 'BASE_DIR', directory), \
                patch.object(container_main.config, 'GUNICORN_WORKERS', 4), \
                patch('models.database_init.init_database'), \
                patch('models.storage.database.get_database'), \
                patch.object(container_main.signal, 'signal'), \
                patch.object(container_main, '_start',
                             side_effect=[object(), object(), object(), RuntimeError('web start')]) as start, \
                patch.object(container_main, '_stop'), \
                patch.object(container_main, '_wait_chroma'):
            with self.assertRaisesRegex(RuntimeError, 'web start'):
                container_main.main()
            for call, role in zip(start.call_args_list[1:3], ('scheduler', 'background')):
                self.assertEqual(call.args[0],
                                 [container_main.sys.executable, '-m', f'runtime.{role}_main'])

    def test_chroma_log_is_written_under_project_logs(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(container_main.config, 'BASE_DIR', directory), \
                patch.object(container_main.config, 'GUNICORN_WORKERS', 4), \
                patch('models.database_init.init_database'), \
                patch('models.storage.database.get_database'), \
                patch.object(container_main.signal, 'signal'), \
                patch.object(container_main, '_start') as start, \
                patch.object(container_main, '_stop'), \
                patch.object(container_main, '_wait_chroma', side_effect=RuntimeError('stop after start')):
            with self.assertRaisesRegex(RuntimeError, 'stop after start'):
                container_main.main()
            command = start.call_args.args[0]
            self.assertIn('--log-path', command)
            self.assertEqual(command[command.index('--log-path') + 1],
                             os.path.join(directory, 'logs', 'chroma.log'))
            self.assertTrue(os.path.isdir(os.path.join(directory, 'logs')))

    def test_multiworker_health_requires_every_role(self):
        commands = {'2': b'chroma run\0', '3': b'python -m runtime.scheduler_main\0',
                    '4': b'python -m runtime.background_main\0', '5': b'gunicorn\0'}

        def open_proc(path, mode='r', **_kwargs):
            if path.endswith('/children'):
                return StringIO(' '.join(commands))
            return BytesIO(commands[path.split('/')[2]])

        response = type('Response', (), {'status': 200, '__enter__': lambda self: self,
                                        '__exit__': lambda self, *_args: None})()
        with patch.object(container_main.config, 'GUNICORN_WORKERS', 2), \
                patch.object(container_main, 'urlopen', return_value=response), \
                patch.object(container_main, '_dependencies_ready', return_value=True), \
                patch('builtins.open', side_effect=open_proc):
            self.assertEqual(container_main.readinesscheck(), 0)
            del commands['4']
            self.assertEqual(container_main.readinesscheck(), 1)

    def test_health_fails_when_required_dependency_is_unavailable(self):
        response = type('Response', (), {'status': 200, '__enter__': lambda self: self,
                                        '__exit__': lambda self, *_args: None})()
        with patch.object(container_main.config, 'GUNICORN_WORKERS', 1), \
                patch.object(container_main, 'urlopen', return_value=response), \
                patch.object(container_main, '_dependencies_ready', return_value=False):
            self.assertEqual(container_main.readinesscheck(), 1)

    def test_background_exit_restarts_only_failed_role(self):
        from types import SimpleNamespace
        live = lambda pid: SimpleNamespace(pid=pid, poll=lambda: None)
        dead = SimpleNamespace(pid=2, poll=lambda: 1, returncode=1)
        chroma, job, web, replacement = live(1), live(3), live(4), live(5)
        clock = [0]
        handlers = {}

        def sleep(_seconds):
            clock[0] += 3
            if clock[0] >= 6:
                handlers[container_main.signal.SIGTERM](None, None)

        with tempfile.TemporaryDirectory() as directory, \
                patch.object(container_main.config, 'BASE_DIR', directory), \
                patch.object(container_main.config, 'GUNICORN_WORKERS', 4), \
                patch('models.database_init.init_database'), \
                patch('models.storage.database.get_database'), \
                patch.object(container_main.signal, 'signal', side_effect=lambda sig, fn: handlers.update({sig: fn})), \
                patch.object(container_main, '_start', side_effect=[chroma, dead, job, web, replacement]) as start, \
                patch.object(container_main, '_wait_chroma'), \
                patch.object(container_main, '_stop') as stop, \
                patch.object(container_main.time, 'monotonic', side_effect=lambda: clock[0]), \
                patch.object(container_main.time, 'sleep', side_effect=sleep):
            self.assertEqual(container_main.main(), 0)
            self.assertEqual(start.call_count, 5)
            self.assertEqual(start.call_args.args[1]['JXAI_PROCESS_ROLE'], 'scheduler')
            stop.assert_called_once_with([chroma, replacement, job, web])

    def test_liveness_survives_dependency_failure(self):
        response = type('Response', (), {'status': 200, '__enter__': lambda self: self,
                                        '__exit__': lambda self, *_args: None})()
        with patch.object(container_main, 'urlopen', return_value=response), \
                patch.object(container_main, '_dependencies_ready', side_effect=AssertionError('must not probe')):
            self.assertEqual(container_main.healthcheck(), 0)

    def test_single_worker_uses_legacy_gunicorn_entry(self):
        with patch.object(container_main.config, 'GUNICORN_WORKERS', 1), \
                patch('models.database_init.init_database', side_effect=AssertionError('new bootstrap')), \
                patch.object(container_main.os, 'execvp', side_effect=RuntimeError('exec')) as execute:
            with self.assertRaisesRegex(RuntimeError, 'exec'):
                container_main.main()
            execute.assert_called_once_with(
                'gunicorn', ['gunicorn', '-c', 'gunicorn.conf.py', 'wsgi:app'])


if __name__ == '__main__':
    unittest.main()

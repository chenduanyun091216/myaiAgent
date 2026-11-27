import logging
import threading
import unittest
from unittest.mock import Mock

from models.vector.import_process import run_import_worker, start_import_process, start_import_processes, stop_import_processes


class FakeSignal:
    SIGALRM = 14
    ITIMER_REAL = 0

    def __init__(self, fail_seconds=None):
        self.calls = []
        self.fail_seconds = fail_seconds

    def signal(self, signum, handler):
        self.calls.append(('signal', signum, handler))
        return 'previous-handler'

    def setitimer(self, timer, seconds):
        self.calls.append(('timer', timer, seconds))
        if seconds == self.fail_seconds:
            raise RuntimeError(f'timer failure: {seconds}')


class FakeProcess:
    def __init__(self, *, alive=False, exitcode=0):
        self.alive = alive
        self.exitcode = exitcode
        self.started = False
        self.terminated = False
        self.join_calls = []

    def start(self):
        self.started = True
        self.alive = True

    def is_alive(self):
        return self.alive

    def terminate(self):
        self.terminated = True
        self.alive = False

    def join(self, timeout=None):
        self.join_calls.append(timeout)


class FakeThread:
    def __init__(self, *, fail_start=False, on_join=None):
        self.fail_start = fail_start
        self.on_join = on_join
        self.started = False
        self.joined = False

    def start(self):
        if self.fail_start:
            raise RuntimeError('watcher start failed')
        self.started = True

    def join(self):
        self.joined = True
        if self.on_join:
            self.on_join()


class ImportProcessTest(unittest.TestCase):
    def run_worker(self, *, signal_module=None, run_sync=None):
        events = []
        logger = Mock(spec=logging.Logger)
        run_import_worker(
            'task-1', 'file.txt', b'data', 'collection', 600, 30,
            timeout_getter=lambda: 10,
            run_sync=run_sync or (lambda *_args: events.append('run')),
            invalid_request_exception=ValueError,
            update_task=lambda task_id, **values: events.append(('update', task_id, values)),
            release_slot=lambda task_id: events.append(('release', task_id)),
            logger=logger,
            signal_module=signal_module or FakeSignal(),
        )
        return events, logger

    def test_success_restores_alarm_and_releases_slot(self):
        fake_signal = FakeSignal()
        events, _logger = self.run_worker(signal_module=fake_signal)
        self.assertEqual(events, ['run', ('release', 'task-1')])
        self.assertEqual([call[:3] for call in fake_signal.calls], [
            ('signal', FakeSignal.SIGALRM, fake_signal.calls[0][2]),
            ('timer', FakeSignal.ITIMER_REAL, 10),
            ('timer', FakeSignal.ITIMER_REAL, 0),
            ('signal', FakeSignal.SIGALRM, 'previous-handler'),
        ])

    def test_worker_error_marks_task_failed_then_releases_slot(self):
        events, logger = self.run_worker(run_sync=Mock(side_effect=RuntimeError('worker failed')))
        self.assertEqual(events, [
            ('update', 'task-1', {'status': 'failed', 'error': 'RuntimeError: worker failed'}),
            ('release', 'task-1'),
        ])
        logger.exception.assert_called_once()

    def test_alarm_cancel_failure_still_restores_handler_and_releases_slot(self):
        fake_signal = FakeSignal(fail_seconds=0)
        events = []
        with self.assertRaisesRegex(RuntimeError, 'timer failure: 0'):
            run_import_worker(
                'task-1', 'file.txt', b'data', 'collection', 600, 30,
                timeout_getter=lambda: 10,
                run_sync=lambda *_args: None,
                invalid_request_exception=ValueError,
                update_task=lambda *_args, **_kwargs: None,
                release_slot=lambda task_id: events.append(('release', task_id)),
                logger=Mock(spec=logging.Logger),
                signal_module=fake_signal,
            )
        self.assertEqual(fake_signal.calls[-1], ('signal', FakeSignal.SIGALRM, 'previous-handler'))
        self.assertEqual(events, [('release', 'task-1')])

    def test_alarm_setup_failure_still_restores_handler_and_releases_slot(self):
        fake_signal = FakeSignal(fail_seconds=10)
        events, _logger = self.run_worker(signal_module=fake_signal)
        self.assertEqual(events[0][0:2], ('update', 'task-1'))
        self.assertEqual(events[-1], ('release', 'task-1'))
        self.assertEqual(fake_signal.calls[-1], ('signal', FakeSignal.SIGALRM, 'previous-handler'))

    def test_start_tracks_process_and_watcher_for_lifespan_cleanup(self):
        process = FakeProcess()
        watcher_thread = FakeThread()
        processes, watchers = {}, {}
        lock = threading.Lock()
        context = Mock()
        context.Process.return_value = process
        thread_factory = Mock(return_value=watcher_thread)

        start_import_process(
            'task-1', 'file.txt', b'data', 'collection', 600, 30,
            process_context=context, worker=Mock(), processes=processes, lock=lock,
            watcher=Mock(), thread_factory=thread_factory, watchers=watchers,
        )

        self.assertTrue(process.started)
        self.assertTrue(watcher_thread.started)
        self.assertIs(processes['task-1'], process)
        self.assertIs(watchers['task-1'], watcher_thread)

    def test_watcher_start_failure_terminates_started_process_and_clears_tracking(self):
        process = FakeProcess()
        watcher_thread = FakeThread(fail_start=True)
        processes, watchers = {}, {}
        context = Mock()
        context.Process.return_value = process

        with self.assertRaisesRegex(RuntimeError, 'watcher start failed'):
            start_import_process(
                'task-1', 'file.txt', b'data', 'collection', 600, 30,
                process_context=context, worker=Mock(), processes=processes, lock=threading.Lock(),
                watcher=Mock(), thread_factory=lambda **_kwargs: watcher_thread, watchers=watchers,
            )

        self.assertTrue(process.terminated)
        self.assertEqual(process.join_calls, [10])
        self.assertEqual(processes, {})
        self.assertEqual(watchers, {})

    def test_shutdown_does_not_miss_process_while_watcher_is_created(self):
        process = FakeProcess()
        watcher_thread = FakeThread()
        processes, watchers = {}, {}
        accepting = {'value': True}
        context = Mock()
        context.Process.return_value = process
        factory_entered = threading.Event()
        continue_factory = threading.Event()
        start_errors = []

        def thread_factory(**_kwargs):
            factory_entered.set()
            continue_factory.wait(timeout=2)
            return watcher_thread

        lock = threading.Lock()
        def start():
            try:
                start_import_process(
                    'task-1', 'file.txt', b'data', 'collection', 600, 30,
                    process_context=context, worker=Mock(), processes=processes, lock=lock,
                    watcher=Mock(), thread_factory=thread_factory, watchers=watchers,
                    accepting=accepting,
                )
            except Exception as exc:
                start_errors.append(exc)

        starter = threading.Thread(target=start)
        starter.start()
        self.assertTrue(factory_entered.wait(timeout=2))
        try:
            stop_import_processes(
                processes, watchers, lock, mark_failed=Mock(), logger=Mock(spec=logging.Logger),
                accepting=accepting,
            )
        finally:
            continue_factory.set()
            starter.join(timeout=2)

        self.assertFalse(starter.is_alive())
        self.assertEqual(len(start_errors), 1)
        self.assertRegex(str(start_errors[0]), '应用正在关闭')
        self.assertFalse(process.started)
        self.assertFalse(process.is_alive())
        self.assertEqual(processes, {})
        self.assertEqual(watchers, {})

    def test_shutdown_waits_until_started_watcher_is_registered(self):
        process = FakeProcess()
        processes, watchers = {}, {}
        accepting = {'value': True}
        context = Mock()
        context.Process.return_value = process
        start_entered = threading.Event()
        continue_start = threading.Event()
        shutdown_done = threading.Event()
        lock = threading.Lock()

        class BlockingThread(FakeThread):
            def start(self):
                start_entered.set()
                continue_start.wait(timeout=2)
                self.started = True

            def join(self):
                if not self.started:
                    raise RuntimeError('cannot join thread before it is started')
                super().join()

        watcher_thread = BlockingThread()
        start_errors = []

        def start():
            try:
                start_import_process(
                    'task-1', 'file.txt', b'data', 'collection', 600, 30,
                    process_context=context, worker=Mock(), processes=processes, lock=lock,
                    watcher=Mock(), thread_factory=lambda **_kwargs: watcher_thread,
                    watchers=watchers, accepting=accepting,
                )
            except Exception as exc:
                start_errors.append(exc)

        starter = threading.Thread(target=start)
        starter.start()
        self.assertTrue(start_entered.wait(timeout=2))
        mark_failed = Mock()

        def stop():
            stop_import_processes(
                processes, watchers, lock, mark_failed=mark_failed,
                logger=Mock(spec=logging.Logger), accepting=accepting,
            )
            shutdown_done.set()

        shutdown = threading.Thread(target=stop)
        shutdown.start()
        self.assertFalse(shutdown_done.wait(timeout=0.05))
        continue_start.set()
        starter.join(timeout=2)
        shutdown.join(timeout=2)

        self.assertFalse(starter.is_alive())
        self.assertFalse(shutdown.is_alive())
        self.assertEqual(start_errors, [])
        self.assertTrue(watcher_thread.joined)
        self.assertTrue(process.terminated)
        self.assertEqual(processes, {})
        self.assertEqual(watchers, {})
        mark_failed.assert_called_once_with('task-1', '应用关闭时导入监控线程已退出')

    def test_lifespan_cleanup_waits_for_watcher_then_reaps_process(self):
        process = FakeProcess(alive=True)
        watcher_thread = FakeThread(on_join=lambda: setattr(process, 'alive', False))
        processes, watchers = {'task-1': process}, {'task-1': watcher_thread}
        mark_failed = Mock()

        stop_import_processes(
            processes, watchers, threading.Lock(), mark_failed=mark_failed,
            logger=Mock(spec=logging.Logger),
        )

        self.assertTrue(watcher_thread.joined)
        self.assertEqual(processes, {})
        self.assertEqual(watchers, {})
        mark_failed.assert_not_called()

    def test_lifespan_cleanup_terminates_orphan_and_marks_import_failed(self):
        process = FakeProcess(alive=True)
        watcher_thread = FakeThread()
        processes, watchers = {'task-1': process}, {'task-1': watcher_thread}
        mark_failed = Mock()

        stop_import_processes(
            processes, watchers, threading.Lock(), mark_failed=mark_failed,
            logger=Mock(spec=logging.Logger),
        )

        self.assertTrue(process.terminated)
        self.assertEqual(process.join_calls, [10])
        mark_failed.assert_called_once_with('task-1', '应用关闭时导入监控线程已退出')
        self.assertEqual(processes, {})
        self.assertEqual(watchers, {})

    def test_lifespan_restart_reopens_import_registration(self):
        accepting = {'value': False}

        start_import_processes(accepting, threading.Lock())

        self.assertTrue(accepting['value'])


if __name__ == '__main__':
    unittest.main()

import threading
import unittest
from unittest.mock import Mock, patch

from models.data_integration.service import DataIntegrationService
from models.scheduler.service import SchedulerService
from models.workflow.service import WorkflowService
from models.wichat import retention


class BackgroundSchedulerLifecycleTest(unittest.TestCase):
    def _assert_scheduler_can_stop_and_restart(self, start, stop, get_thread, polled):
        try:
            start()
            self.assertTrue(polled.wait(3), "scheduler did not start its first poll")
            first_thread = get_thread()
            self.assertIsNotNone(first_thread)

            start()
            self.assertIs(get_thread(), first_thread, "repeated start created another thread")

            stop()
            self.assertFalse(first_thread.is_alive(), "stop did not join the scheduler thread")

            polled.clear()
            start()
            self.assertTrue(polled.wait(3), "scheduler did not restart")
            second_thread = get_thread()
            self.assertIsNot(second_thread, first_thread)
            stop()
            self.assertFalse(second_thread.is_alive())
        finally:
            stop()


    def test_integration_scheduler_stops_and_restarts(self):
        polled = threading.Event()
        with patch.object(DataIntegrationService, "__init__", return_value=None), patch.object(
            DataIntegrationService, "list_due_strategies", side_effect=lambda: (polled.set(), [])[1]
        ):
            self._assert_scheduler_can_stop_and_restart(
                DataIntegrationService.start_scheduler,
                DataIntegrationService.stop_scheduler,
                lambda: DataIntegrationService._scheduler_thread,
                polled,
            )

    def test_task_scheduler_stops_and_restarts(self):
        polled = threading.Event()
        with patch.object(SchedulerService, "__init__", return_value=None), patch.object(
            SchedulerService, "dispatch_due_tasks", side_effect=lambda: polled.set()
        ):
            self._assert_scheduler_can_stop_and_restart(
                SchedulerService.start_scheduler,
                SchedulerService.stop_scheduler,
                lambda: SchedulerService._scheduler_thread,
                polled,
            )

    def test_wichat_retention_stops_and_restarts(self):
        polled = threading.Event()
        with patch.object(
            retention, "cleanup_expired_wichat_attachments", side_effect=lambda: (polled.set(), 0)[1]
        ), patch("models.wichat.sync.cleanup_events"):
            self._assert_scheduler_can_stop_and_restart(
                retention.start_wichat_attachment_retention,
                retention.stop_wichat_attachment_retention,
                lambda: retention._scheduler_thread,
                polled,
            )

    def test_wichat_retention_shutdown_waits_for_current_cleanup(self):
        cleanup_started = threading.Event()
        release_cleanup = threading.Event()
        stop_finished = threading.Event()

        def blocked_cleanup():
            cleanup_started.set()
            release_cleanup.wait(3)
            return 0

        with patch.object(retention, "cleanup_expired_wichat_attachments", side_effect=blocked_cleanup), patch(
            "models.wichat.sync.cleanup_events"
        ):
            retention.start_wichat_attachment_retention()
            try:
                self.assertTrue(cleanup_started.wait(3))
                stopper = threading.Thread(
                    target=lambda: (retention.stop_wichat_attachment_retention(), stop_finished.set())
                )
                stopper.start()
                self.assertFalse(stop_finished.wait(0.05))
                release_cleanup.set()
                self.assertTrue(stop_finished.wait(3))
                stopper.join()
                self.assertIsNone(retention._scheduler_thread)
            finally:
                release_cleanup.set()
                retention.stop_wichat_attachment_retention()

    def test_workflow_executor_shutdown_waits_and_clears_pool(self):
        previous = WorkflowService._executor
        executor = Mock()
        WorkflowService._executor = executor
        try:
            WorkflowService.shutdown_executor()
            executor.shutdown.assert_called_once_with(wait=True)
            self.assertIsNone(WorkflowService._executor)
        finally:
            WorkflowService._executor = previous

    def test_scheduler_instances_share_one_worker_pool(self):
        previous = SchedulerService._executor
        executor = Mock()
        SchedulerService._executor = None
        first = SchedulerService(mysql_client=Mock(), orm_client=Mock())
        second = SchedulerService(mysql_client=Mock(), orm_client=Mock())
        try:
            with patch("models.scheduler.execution.ThreadPoolExecutor", return_value=executor) as pool_factory:
                first._submit_task(1, 11, "manual")
                second._submit_task(2, 22, "schedule")
            pool_factory.assert_called_once()
            self.assertEqual(executor.submit.call_count, 2)
            SchedulerService.shutdown_executor()
            executor.shutdown.assert_called_once_with(wait=True)
        finally:
            SchedulerService._executor = previous


if __name__ == "__main__":
    unittest.main()

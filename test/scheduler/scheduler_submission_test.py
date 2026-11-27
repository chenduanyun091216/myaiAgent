"""Task submission uses a real executor and disposable ORM storage."""
import unittest
from datetime import datetime
from unittest.mock import Mock

from sqlalchemy import update
from models.scheduler.entities import SchedulerTask
from models.wichat.entities import AbaoOutbox
from models.scheduler.service import SchedulerService
from test.storage.support import isolated_storage


class SchedulerSubmissionTest(unittest.TestCase):
    def make_service(self):
        SchedulerService.shutdown_executor()
        sql = Mock(last_error=None)
        sql.execute_query.return_value = [{"value": 1}]
        service = SchedulerService(mysql_client=sql, oracle_client=object())
        task = service.create_task(
            "alice", task_name="submission", task_type="sql",
            config_data={"target_db": "mysql", "mode": "query", "sql_text": "SELECT 1"},
            schedule_type="interval", schedule={"interval_value": 1, "interval_unit": "minute"},
        )
        service.orm.execute_update(update(SchedulerTask).where(SchedulerTask.id == task["id"]).values(next_run_at=datetime(2000, 1, 1)))
        return service, task, sql

    def check_submission(self, scheduled):
        with isolated_storage():
            service, task, sql = self.make_service()
            try:
                if scheduled:
                    self.assertEqual(service.dispatch_due_tasks(), 1)
                else:
                    self.assertGreater(service.run_task_now(task["id"], "alice"), 0)
            finally:
                SchedulerService.shutdown_executor()
            sql.execute_query.assert_called_once_with("SELECT 1")
            self.assertEqual(service.get_task(task["id"])["last_run_status"], "success")
            runs = service.list_runs(task["id"])
            self.assertEqual(len(runs), 1)
            self.assertEqual(runs[0]["status"], "success")
            self.assertEqual(runs[0]["trigger_type"], "schedule" if scheduled else "manual")

    def test_manual_submission_creates_executor_and_finishes(self):
        self.check_submission(False)

    def test_due_submission_creates_executor_and_finishes(self):
        self.check_submission(True)

    def test_rejected_submission_releases_task_and_finishes_run(self):
        for scheduled in (False, True):
            with self.subTest(scheduled=scheduled), isolated_storage():
                service, task, sql = self.make_service()
                previous = SchedulerService._executor
                mock_executor = Mock()
                mock_executor.submit.side_effect = RuntimeError("executor unavailable")
                SchedulerService._executor = mock_executor
                try:
                    with self.assertRaisesRegex(RuntimeError, "executor unavailable"):
                        if scheduled:
                            service.dispatch_due_tasks()
                        else:
                            service.run_task_now(task["id"], "alice")
                finally:
                    SchedulerService._executor = previous
                sql.execute_query.assert_not_called()
                self.assertEqual(service.get_task(task["id"])["last_run_status"], "failed")
                runs = service.list_runs(task["id"])
                self.assertEqual(runs[0]["status"], "failed")
                self.assertIsNotNone(runs[0]["finished_at"])
                events = service.orm.execute_query(AbaoOutbox.__table__.select())
                self.assertEqual(1, len(events))
                self.assertEqual("scheduler_failed", events[0]["event_type"])


if __name__ == "__main__":
    unittest.main()

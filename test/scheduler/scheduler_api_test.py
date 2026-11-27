"""定时调度管理接口：鉴权、权限与请求参数映射。"""
import asyncio
import unittest
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from models.scheduler.service import SchedulerError
from views.scheduler_view import scheduler_manager_router

PREFIX = "/jxai/apijson/manager/scheduler"


class FakeSchedulerService:
    def __init__(self, created_by="alice"):
        self.task = {"id": 1, "task_name": "每日同步", "created_by": created_by, "enabled": True}
        self.calls = []

    def list_tasks(self, owner=None):
        self.calls.append(("list_tasks", owner))
        return [self.task]

    def summary(self, owner=None):
        return {"today_total": 4, "today_failed": 1, "today_running": 0}

    def get_task(self, task_id):
        return self.task if int(task_id) == 1 else None

    def create_task(self, created_by, **kwargs):
        self.calls.append(("create_task", created_by, kwargs))
        return dict(self.task, task_name=kwargs["task_name"])

    def update_task(self, task_id, **kwargs):
        self.calls.append(("update_task", task_id, kwargs))
        return dict(self.task, task_name=kwargs["task_name"])

    def delete_task(self, task_id):
        self.calls.append(("delete_task", task_id))
        return True

    def set_task_enabled(self, task_id, enabled):
        self.calls.append(("set_task_enabled", task_id, enabled))
        return dict(self.task, enabled=enabled)

    def run_task_now(self, task_id, triggered_by):
        self.calls.append(("run_task_now", task_id, triggered_by))
        return 12

    def list_runs(self, task_id, limit, offset):
        self.calls.append(("list_runs", task_id, limit, offset))
        return [{"id": 3, "task_id": task_id, "status": "success"}][:limit]

    def count_runs(self, task_id):
        self.calls.append(("count_runs", task_id))
        return 1

    def get_run(self, run_id):
        if int(run_id) != 3:
            return None
        return {"id": run_id, "task_id": 1, "status": "success", "detail": '{"rows": 2}'}

    def preview_schedule(self, schedule_type, schedule, count):
        self.calls.append(("preview_schedule", schedule_type, schedule, count))
        return ["2026-09-16 02:00:00", "2026-09-17 02:00:00", "2026-09-18 02:00:00"]


class SchedulerApiTest(unittest.TestCase):
    def test_history_total_counts_only_the_requested_task(self):
        from datetime import datetime
        from sqlalchemy import insert
        from client.orm_client import ORMClient
        from models.scheduler.repository import SchedulerRepositoryMixin, SchedulerRun_table
        from test.storage.support import isolated_storage

        with isolated_storage():
            repository = SchedulerRepositoryMixin()
            repository.orm = ORMClient()
            for task_id in (1, 1, 2):
                repository.orm.execute_insert(insert(SchedulerRun_table).values(
                    task_id=task_id, task_name='测试任务', task_type='sql', started_at=datetime.now(),
                ))
            self.assertEqual(repository.count_runs(1), 2)
            self.assertEqual(repository.count_runs(2), 1)
            self.assertEqual(repository.count_runs(3), 0)

    def test_metrics_count_failed_runs_even_when_the_task_later_succeeds(self):
        from sqlalchemy import insert, func
        from client.orm_client import ORMClient
        from models.scheduler.repository import SchedulerRepositoryMixin, SchedulerRun_table, SchedulerTask_table
        from test.storage.support import isolated_storage

        with isolated_storage():
            repository = SchedulerRepositoryMixin()
            repository.orm = ORMClient()
            task_id = repository.orm.execute_insert(insert(SchedulerTask_table).values(
                task_name='同步', task_type='sql', config_json='{}', schedule_type='daily',
                schedule_json='{}', created_by='alice', last_run_status='success',
            ))
            for status in ('failed', 'success'):
                repository.orm.execute_insert(insert(SchedulerRun_table).values(
                    task_id=task_id, task_name='同步', task_type='sql',
                    status=status, started_at=func.current_timestamp(),
                ))
            self.assertEqual(repository.summary(by_task=True)['by_task'][task_id], {
                'today_total': 2, 'today_success': 1, 'today_failed': 1, 'today_running': 0,
            })
            self.assertEqual(repository.summary(), {'today_total': 2, 'today_success': 1, 'today_failed': 1, 'today_running': 0})

    def test_endpoints_require_login(self):
        app = FastAPI()
        app.include_router(scheduler_manager_router)

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                with patch("views.scheduler_view._current_user", return_value=None):
                    self.assertEqual((await client.post(f"{PREFIX}/tasks/query", json={})).status_code, 401)
                    self.assertEqual((await client.post(f"{PREFIX}/options", json={})).status_code, 401)
                    self.assertEqual((await client.post(f"{PREFIX}/preview", json={})).status_code, 401)
                    self.assertEqual((await client.post(f"{PREFIX}/tasks", json={})).status_code, 401)
                    self.assertEqual((await client.post(f"{PREFIX}/tasks/1/run")).status_code, 401)
                    self.assertEqual((await client.post(f"{PREFIX}/tasks/1/runs", json={})).status_code, 401)
                    self.assertEqual((await client.post(f"{PREFIX}/runs/3", json={})).status_code, 401)

        with patch("views.scheduler_view._service", return_value=FakeSchedulerService()):
            asyncio.run(check())

    def test_task_payload_is_mapped_to_service_arguments(self):
        app = FastAPI()
        app.include_router(scheduler_manager_router)
        service = FakeSchedulerService()

        body = {
            "task_name": "每日同步",
            "task_type": "sql",
            "config": {"target_db": "mysql", "mode": "update", "sql_text": "CALL sp_sync()"},
            "schedule_type": "interval",
            "schedule": {"interval_value": 30, "interval_unit": "minute"},
            "timeout_seconds": 120,
            "retry_times": 2,
            "retry_interval_seconds": 5,
            "enabled": True,
        }

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                with patch("views.scheduler_view._current_user", return_value={"username": "alice", "is_admin": False}):
                    response = await client.post(f"{PREFIX}/tasks", json=body)
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json()["task"]["task_name"], "每日同步")
                    self.assertEqual((await client.put(f"{PREFIX}/tasks/1", json=body)).status_code, 200)
                    self.assertEqual((await client.post(f"{PREFIX}/tasks/1/enabled", json={"enabled": False})).status_code, 200)
                    self.assertEqual((await client.delete(f"{PREFIX}/tasks/1")).status_code, 200)
                    preview = await client.post(f"{PREFIX}/preview", json={"schedule_type": "daily", "schedule": {"time": "02:00"}})
                    self.assertEqual(preview.status_code, 200)
                    self.assertEqual(preview.json()["next_run_times"][0], "2026-09-16 02:00:00")

        with patch("views.scheduler_view._service", return_value=service):
            asyncio.run(check())

        created = next(call for call in service.calls if call[0] == "create_task")
        self.assertEqual(created[1], "alice")
        self.assertEqual(created[2]["config_data"]["sql_text"], "CALL sp_sync()")
        self.assertEqual(created[2]["schedule"], {"interval_value": 30, "interval_unit": "minute"})
        self.assertEqual(created[2]["timeout_seconds"], 120)
        self.assertEqual(service.calls[-1][0], "preview_schedule")
        self.assertEqual(service.calls[-1][3], 3)

    def test_listing_returns_all_tasks_to_every_user(self):
        app = FastAPI()
        app.include_router(scheduler_manager_router)
        service = FakeSchedulerService()

        async def check(username, is_admin):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                with patch("views.scheduler_view._current_user", return_value={"username": username, "is_admin": is_admin}):
                    response = await client.post(f"{PREFIX}/tasks/query", json={})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json()["summary"]["today_total"], 4)

        with patch("views.scheduler_view._service", return_value=service):
            asyncio.run(check("alice", False))
            asyncio.run(check("root", True))

        self.assertEqual(service.calls[0], ("list_tasks", None))
        self.assertEqual(service.calls[1], ("list_tasks", None))

    def test_persisted_task_retains_owner_for_api_permissions(self):
        from models.scheduler.service import SchedulerService
        from test.storage.support import isolated_storage

        app = FastAPI()
        app.include_router(scheduler_manager_router)
        body = {
            "task_name": "本人任务",
            "task_type": "sql",
            "config": {"target_db": "mysql", "mode": "query", "sql_text": "SELECT 1"},
            "schedule_type": "interval",
            "schedule": {"interval_value": 30, "interval_unit": "minute"},
        }

        async def check(service):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                with patch("views.scheduler_view._current_user", return_value={"username": "alice", "is_admin": False}):
                    created = await client.post(f"{PREFIX}/tasks", json=body)
                    self.assertEqual(created.status_code, 200)
                    task = created.json()["task"]
                    self.assertEqual(task.get("created_by"), "alice")
                    path = f"{PREFIX}/tasks/{task['id']}"
                    listed = (await client.post(f"{PREFIX}/tasks/query", json={})).json()["tasks"]
                    self.assertEqual(listed[0]["created_by"], "alice")
                    self.assertEqual((await client.post(path, json={})).json()["task"]["created_by"], "alice")
                    self.assertEqual((await client.put(path, json=body)).status_code, 200)
                    self.assertEqual((await client.post(path + "/enabled", json={"enabled": False})).status_code, 200)
                    self.assertEqual((await client.post(path + "/runs", json={})).status_code, 200)
                    with patch.object(service, "run_task_now", return_value=7) as submit:
                        self.assertEqual((await client.post(path + "/run")).status_code, 202)
                        submit.assert_called_once_with(task["id"], "alice")
                with patch("views.scheduler_view._current_user", return_value={"username": "bob", "is_admin": False}):
                    self.assertEqual((await client.post(path, json={})).status_code, 200)
                    self.assertEqual((await client.put(path, json=body)).status_code, 403)
                    self.assertEqual((await client.post(path + "/enabled", json={"enabled": True})).status_code, 403)
                    # 运行记录列表是只读，非 owner 也可查看（首屏自动加载不再 403）。
                    self.assertEqual((await client.post(path + "/runs", json={})).status_code, 200)
                    self.assertEqual((await client.post(path + "/run")).status_code, 403)
                    self.assertEqual((await client.delete(path)).status_code, 403)
                with patch("views.scheduler_view._current_user", return_value={"username": "root", "is_admin": True}):
                    self.assertEqual((await client.post(path + "/enabled", json={"enabled": True})).status_code, 200)
                with patch("views.scheduler_view._current_user", return_value={"username": "alice", "is_admin": False}):
                    self.assertEqual((await client.delete(path)).status_code, 200)

        with isolated_storage():
            service = SchedulerService(mysql_client=object(), oracle_client=object())
            with patch("views.scheduler_view._service", return_value=service):
                asyncio.run(check(service))

    def test_other_users_cannot_touch_someone_elses_task(self):
        app = FastAPI()
        app.include_router(scheduler_manager_router)
        service = FakeSchedulerService(created_by="bob")

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                with patch("views.scheduler_view._current_user", return_value={"username": "alice", "is_admin": False}):
                    self.assertEqual((await client.put(f"{PREFIX}/tasks/1", json={"task_name": "x"})).status_code, 403)
                    self.assertEqual((await client.post(f"{PREFIX}/tasks/1/run")).status_code, 403)
                    # 运行记录列表只读，非 owner 也可查看；单条详情 /runs/3 仍 403。
                    self.assertEqual((await client.post(f"{PREFIX}/tasks/1/runs", json={})).status_code, 200)
                    self.assertEqual((await client.delete(f"{PREFIX}/tasks/1")).status_code, 403)
                    self.assertEqual((await client.post(f"{PREFIX}/tasks/1/enabled", json={"enabled": True})).status_code, 403)
                    self.assertEqual((await client.post(f"{PREFIX}/tasks/1", json={})).status_code, 200)
                    self.assertEqual((await client.post(f"{PREFIX}/runs/3", json={})).status_code, 403)
                with patch("views.scheduler_view._current_user", return_value={"username": "root", "is_admin": True}):
                    self.assertEqual((await client.post(f"{PREFIX}/tasks/1/run")).status_code, 202)

        with patch("views.scheduler_view._service", return_value=service):
            asyncio.run(check())

    def test_run_now_and_history(self):
        app = FastAPI()
        app.include_router(scheduler_manager_router)
        service = FakeSchedulerService()

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                with patch("views.scheduler_view._current_user", return_value={"username": "alice", "is_admin": False}):
                    response = await client.post(f"{PREFIX}/tasks/1/run")
                    self.assertEqual(response.status_code, 202)
                    self.assertEqual(response.json()["run_id"], 12)
                    runs = await client.post(f"{PREFIX}/tasks/1/runs", json={"limit": 20, "offset": 0})
                    self.assertEqual(runs.status_code, 200)
                    self.assertEqual(runs.json()["runs"][0]["id"], 3)
                    self.assertFalse(runs.json()["has_more"])
                    self.assertEqual([runs.json()[key] for key in ('pageSize', 'pageNum', 'total')], [20, 1, 1])
                    detail = await client.post(f"{PREFIX}/runs/3", json={})
                    self.assertEqual(detail.status_code, 200)
                    self.assertIn("rows", detail.json()["run"]["detail"])
                    self.assertEqual((await client.post(f"{PREFIX}/runs/999", json={})).status_code, 404)

        with patch("views.scheduler_view._service", return_value=service):
            asyncio.run(check())

        self.assertEqual(service.calls[0], ("run_task_now", 1, "alice"))
        self.assertEqual(service.calls[1], ("list_runs", 1, 21, 0))

    def test_run_history_pages_with_limit_plus_one(self):
        """多取一条用于判断下一页，返回时裁掉，前端才不会出现「加载更多拿不到数据」。"""
        app = FastAPI()
        app.include_router(scheduler_manager_router)

        class LongHistoryService(FakeSchedulerService):
            def count_runs(self, task_id):
                return 42

            def list_runs(self, task_id, limit, offset):
                self.calls.append(("list_runs", task_id, limit, offset))
                return [{"id": index} for index in range(limit)]

        service = LongHistoryService()

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                with patch("views.scheduler_view._current_user", return_value={"username": "alice", "is_admin": False}):
                    response = await client.post(f"{PREFIX}/tasks/1/runs", json={"limit": 20, "offset": 0})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(len(response.json()["runs"]), 20)
                    self.assertTrue(response.json()["has_more"])

        with patch("views.scheduler_view._service", return_value=service):
            asyncio.run(check())

        self.assertEqual(service.calls[0], ("list_runs", 1, 21, 0))

    def test_busy_task_returns_conflict_and_validation_errors_return_400(self):
        app = FastAPI()
        app.include_router(scheduler_manager_router)

        class BusyService(FakeSchedulerService):
            def run_task_now(self, task_id, triggered_by):
                raise SchedulerError("任务正在执行中，请稍后再执行")

            def preview_schedule(self, schedule_type, schedule, count):
                raise SchedulerError("Cron 表达式必须是 5 段：分钟 小时 日 月 星期")

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                with patch("views.scheduler_view._current_user", return_value={"username": "alice", "is_admin": False}):
                    response = await client.post(f"{PREFIX}/tasks/1/run")
                    self.assertEqual(response.status_code, 409)
                    self.assertIn("正在执行", response.json()["error"])
                    preview = await client.post(f"{PREFIX}/preview", json={"schedule_type": "cron", "schedule": {"cron": "bad"}})
                    self.assertEqual(preview.status_code, 400)
                    self.assertIn("Cron", preview.json()["error"])

        with patch("views.scheduler_view._service", return_value=BusyService()):
            asyncio.run(check())


if __name__ == "__main__":
    unittest.main()

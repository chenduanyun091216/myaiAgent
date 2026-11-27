"""Task claiming, execution and runner implementations."""

from models.storage.expressions import date_offset

import asyncio
import json
import logging
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path

import httpx

from config import config
from models.scheduler.definitions import SchedulerError, _json_value, next_run_time
from models.scheduler.repository import TASK_TABLE, RUN_TABLE, _STALE_RUNNING_HOURS
from models.workflow.service import WorkflowService
from models.wichat.memory import AbaoMemoryService


from sqlalchemy import insert, select, update, func, or_, case, bindparam
from models.scheduler.entities import SchedulerRun, SchedulerTask

SchedulerRun_table = SchedulerRun.__table__
SchedulerTask_table = SchedulerTask.__table__

logger = logging.getLogger(__name__)
_QUERY_SQL_RE = re.compile(r"^\s*(?:select|show|desc|describe|explain|with)\b", re.IGNORECASE)
_MAX_PYTHON_OUTPUT_BYTES = 20000


class SchedulerExecutionMixin:
    def _claim_task(self, task_id, require_due):
        t = SchedulerTask_table
        available = (t.c.last_run_status != 'running') if os.getenv('MYAI_PROCESS_ROLE') in {'web', 'scheduler'} else or_(t.c.last_run_status != 'running', t.c.updated_at < date_offset(func.current_timestamp(), -_STALE_RUNNING_HOURS, 'HOUR'))
        conditions = [t.c.id == bindparam('p0'), available]
        if require_due:
            conditions.extend([t.c.enabled == 1, or_(t.c.next_run_at.is_(None), t.c.next_run_at <= func.current_timestamp())])
        affected = self.orm.execute_update(update(t).where(*conditions).values(last_run_status='running', last_run_message='执行中'), (int(task_id),))
        return bool(affected) and not self.orm.last_error

    def _release_claim(self, task_id, message):
        self.orm.execute_update(
            update(SchedulerTask_table).values(last_run_status='failed', last_run_message=bindparam('p0')).where((SchedulerTask_table.c.id == bindparam('p1'))),
            (str(message)[:1000], int(task_id)),
        )

    def _create_run(self, task, trigger_type, triggered_by):
        durable = os.getenv('MYAI_PROCESS_ROLE') in {'web', 'scheduler'}
        started_at = self._database_now()
        scheduled_at = (task.get('next_run_at') or started_at) if trigger_type == 'schedule' else None
        if isinstance(scheduled_at, str):
            scheduled_at = datetime.fromisoformat(scheduled_at)
        run_id = self.orm.execute_insert(
            insert(SchedulerRun_table).values(task_id=bindparam('p0'), task_name=bindparam('p1'), task_type=bindparam('p2'), trigger_type=bindparam('p3'), status='running', job_state='queued' if durable else None, started_at=bindparam('p4'), message='执行中', triggered_by=bindparam('p5'), scheduled_at=bindparam('p6')),
            (task["id"], task["task_name"], task["task_type"], trigger_type, started_at, triggered_by, scheduled_at),
        )
        if not run_id:
            raise RuntimeError(self._mysql_error_message("创建调度运行记录失败"))
        return run_id

    def _submit_task(self, task_id, run_id, trigger_type):
        if os.getenv('MYAI_PROCESS_ROLE') in {'web', 'scheduler'}:
            return
        try:
            with self._executor_lock:
                executor = type(self)._executor
                if executor is None:
                    executor = ThreadPoolExecutor(
                        max_workers=max(1, int(config.SCHEDULER_MAX_WORKERS)),
                        thread_name_prefix="jxai-scheduler",
                    )
                    type(self)._executor = executor
                executor.submit(self.execute_run, task_id, run_id, trigger_type)
        except Exception:
            message = "提交调度任务失败"
            with self.orm.transaction():
                changed = self.orm.execute_update(
                    update(SchedulerRun_table).where(SchedulerRun_table.c.id == run_id,
                        SchedulerRun_table.c.status == 'running').values(
                            status='failed', job_state='failed', finished_at=func.current_timestamp(), message=message,
                        ),
                )
                self._release_claim(task_id, message)
                task = self.get_task(task_id)
                if changed and task:
                    self._queue_abao_failure(self.orm._local.session, task, run_id)
            raise

    def run_task_now(self, task_id, triggered_by):
        """管理台「立即执行」：抢占后异步执行，返回运行记录 id。"""
        task = self.get_task(task_id)
        if not task:
            raise SchedulerError("任务不存在")
        durable = os.getenv('MYAI_PROCESS_ROLE') in {'web', 'scheduler'}
        claimed = False
        try:
            with self.orm.transaction() if durable else nullcontext():
                if not self._claim_task(task_id, require_due=False):
                    raise SchedulerError("任务正在执行中，请稍后再执行")
                claimed = True
                run_id = self._create_run(task, "manual", triggered_by)
        except Exception:
            if not durable and claimed:
                self._release_claim(task_id, "创建运行记录失败")
            raise
        self._submit_task(task_id, run_id, "manual")
        return run_id

    def dispatch_due_tasks(self):
        """取一批到期任务并异步执行，返回本次提交的任务数。"""
        dispatched = 0
        durable = os.getenv('MYAI_PROCESS_ROLE') in {'web', 'scheduler'}
        for task in self.list_due_tasks():
            try:
                with self.orm.transaction() if durable else nullcontext():
                    if not self._claim_task(task["id"], require_due=True):
                        continue
                    run_id = self._create_run(task, "schedule", task.get("created_by") or "scheduler")
            except Exception:
                logger.exception("创建调度运行记录失败: task_id=%s", task["id"])
                if not durable:
                    self._release_claim(task["id"], "创建运行记录失败")
                continue
            self._submit_task(task["id"], run_id, "schedule")
            dispatched += 1
        return dispatched

    # ---------------- 执行 ----------------

    def claim_queued_run(self, owner_id):
        rows = self.orm.execute_query(
            select(SchedulerRun_table.c.id, SchedulerRun_table.c.task_id,
                   SchedulerRun_table.c.trigger_type)
            .where(SchedulerRun_table.c.job_state == 'queued')
            .order_by(SchedulerRun_table.c.id).limit(10)
        ) or []
        for row in rows:
            token = uuid.uuid4().hex
            changed = self.orm.execute_update(
                update(SchedulerRun_table)
                .where(SchedulerRun_table.c.id == row['id'],
                       SchedulerRun_table.c.job_state == 'queued')
                .values(job_state='running', job_owner=owner_id, job_token=token,
                        heartbeat_at=func.current_timestamp(),
                        lease_until=date_offset(func.current_timestamp(),
                                                config.MULTIWORKER_JOB_LEASE_SECONDS, 'SECOND'))
            )
            if changed == 1:
                return row['task_id'], row['id'], row['trigger_type'], token
        return None

    def recover_abandoned_runs(self, owner_id):
        rows = self.orm.execute_query(
            select(SchedulerRun_table.c.id, SchedulerRun_table.c.task_id,
                   SchedulerRun_table.c.trigger_type)
            .where(SchedulerRun_table.c.job_state == 'running',
                   SchedulerRun_table.c.lease_until <= func.current_timestamp())
        ) or []
        message = '工作进程中断，任务未自动重跑；请核查外部副作用后手动重跑'
        for row in rows:
            finished_at = self._database_now()
            with self.orm.transaction():
                changed = self.orm.execute_update(
                    update(SchedulerRun_table)
                    .where(SchedulerRun_table.c.id == row['id'],
                           SchedulerRun_table.c.job_state == 'running',
                           SchedulerRun_table.c.lease_until <= func.current_timestamp())
                    .values(status='failed', job_state='failed', finished_at=finished_at,
                            message=message)
                )
                if changed:
                    task = self.get_task(row['task_id'])
                    if task:
                        self._update_task_after_run(task, row['trigger_type'], finished_at,
                                                    False, message, 0)
                        self._queue_abao_failure(self.orm._local.session, task, row['id'])

    def heartbeat_owned_runs(self, owner_id):
        with self.orm.transaction():
            return self.orm.execute_update(
                update(SchedulerRun_table)
                .where(SchedulerRun_table.c.job_state == 'running',
                       SchedulerRun_table.c.job_owner == owner_id,
                       SchedulerRun_table.c.lease_until > func.current_timestamp())
                .values(heartbeat_at=func.current_timestamp(),
                        lease_until=date_offset(func.current_timestamp(),
                                                config.MULTIWORKER_JOB_LEASE_SECONDS, 'SECOND'))
            )

    def fail_claimed_run(self, task_id, run_id, trigger_type, token, message):
        finished_at = self._database_now()
        with self.orm.transaction():
            changed = self.orm.execute_update(
                update(SchedulerRun_table)
                .where(SchedulerRun_table.c.id == run_id,
                       SchedulerRun_table.c.job_state == 'running',
                       SchedulerRun_table.c.job_token == token,
                       SchedulerRun_table.c.lease_until > func.current_timestamp())
                .values(status='failed', job_state='failed', finished_at=finished_at,
                        message=str(message)[:2000])
            )
            if changed:
                task = self.get_task(task_id)
                if task:
                    self._update_task_after_run(task, trigger_type, finished_at,
                                                False, message, 0)
                    self._queue_abao_failure(self.orm._local.session, task, run_id)

    @staticmethod
    def _queue_abao_failure(session, task, run_id):
        owner = task.get('created_by')
        if not owner or owner == 'scheduler':
            return
        AbaoMemoryService.enqueue_in_session(session, f"scheduler:{run_id}:failed:{owner}", owner,
            'scheduler_failed', {'title': f"定时任务失败：{str(task.get('task_name') or '未命名任务')[:100]}",
            'reason': '任务执行失败，请打开数据管理中的定时调度查看运行详情。'})

    def _job_active(self, run_id, token):
        rows = self.orm.execute_query(
            select(SchedulerRun_table.c.id)
            .where(SchedulerRun_table.c.id == run_id,
                   SchedulerRun_table.c.job_state == 'running',
                   SchedulerRun_table.c.job_token == token,
                   SchedulerRun_table.c.lease_until > func.current_timestamp())
        ) or []
        return bool(rows)

    def execute_run(self, task_id, run_id, trigger_type, job_token=None):
        """执行一次已抢占的任务：按重试策略跑执行器，并把结果写回任务与运行记录。"""
        if job_token and not self._job_active(run_id, job_token):
            return {"success": False, "status": "failed", "message": "任务认领已失效"}
        task = self.get_task(task_id)
        if not task:
            self._finish_run(run_id, "failed", datetime.now(), datetime.now(), 0, "任务已被删除", None, job_token)
            return {"success": False, "status": "failed", "message": "任务已被删除"}
        started_at = self._database_now()
        monotonic_start = time.monotonic()
        attempts = 0
        failure = ""
        message = ""
        detail = None
        while True:
            if job_token and not self._job_active(run_id, job_token):
                return {"success": False, "status": "failed", "message": "任务认领已失效"}
            attempts += 1
            try:
                message, detail = self._execute(task)
                failure = ""
                break
            except Exception as exc:  # 单个任务失败不影响调度线程，所以在这里兜底
                failure = str(exc) if str(exc) else exc.__class__.__name__
                if not isinstance(exc, SchedulerError):
                    logger.exception("定时任务执行异常: task_id=%s", task_id)
                if attempts > task["retry_times"]:
                    break
                if task["retry_interval_seconds"]:
                    time.sleep(min(int(task["retry_interval_seconds"]), 60))
        success = not failure
        duration_ms = int((time.monotonic() - monotonic_start) * 1000)
        try:
            finished_at = self._database_now()
        except Exception:
            finished_at = datetime.now()
        payload = dict(detail or {})
        payload["attempts"] = attempts
        if not success:
            message = f"执行失败：{failure}"
            if attempts > 1:
                message += f"（已重试 {attempts - 1} 次）"
            payload["error"] = failure
        elif attempts > 1:
            message = f"{message}（第 {attempts} 次尝试成功）"
        detail_text = json.dumps(payload, ensure_ascii=False, indent=2, default=str)[:int(config.SCHEDULER_MAX_DETAIL_CHARS)]
        if job_token:
            with self.orm.transaction():
                changed = self._finish_run(run_id, "success" if success else "failed",
                                           started_at, finished_at, duration_ms, message, detail_text, job_token)
                if changed:
                    self._update_task_after_run(task, trigger_type, finished_at, success, message, duration_ms)
                    if not success:
                        self._queue_abao_failure(self.orm._local.session, task, run_id)
            if not changed:
                return {"success": False, "status": "failed", "message": "任务认领已失效"}
        else:
            with self.orm.transaction():
                changed = self._finish_run(run_id, "success" if success else "failed", started_at, finished_at, duration_ms, message, detail_text)
                if changed:
                    self._update_task_after_run(task, trigger_type, finished_at, success, message, duration_ms)
                    if not success:
                        self._queue_abao_failure(self.orm._local.session, task, run_id)
        return {
            "success": success,
            "status": "success" if success else "failed",
            "message": message,
            "duration_ms": duration_ms,
            "attempts": attempts,
            "detail": payload,
        }

    def _finish_run(self, run_id, status, started_at, finished_at, duration_ms, message, detail_text, job_token=None):
        statement = update(SchedulerRun_table).where(SchedulerRun_table.c.id == bindparam('p6'))
        values = dict(status=bindparam('p0'), started_at=bindparam('p1'),
                      finished_at=bindparam('p2'), duration_ms=bindparam('p3'),
                      message=bindparam('p4'), detail=bindparam('p5'))
        if job_token:
            statement = statement.where(SchedulerRun_table.c.job_state == 'running',
                                        SchedulerRun_table.c.job_token == job_token,
                                        SchedulerRun_table.c.lease_until > func.current_timestamp())
            values['job_state'] = 'completed' if status == 'success' else 'failed'
        affected = self.orm.execute_update(
            statement.values(**values),
            (status, started_at, finished_at, duration_ms, str(message)[:2000], detail_text, int(run_id)),
        )
        if not affected and self.orm.last_error:
            logger.error("写入调度运行记录失败: run_id=%s error=%s", run_id, self.orm.last_error)
        return affected

    def _update_task_after_run(self, task, trigger_type, finished_at, success, message, duration_ms):
        params = [finished_at, 'success' if success else 'failed', str(message)[:1000], duration_ms, 0 if success else 1]
        values = dict(
            last_run_at=bindparam('p0'),
            last_run_status=bindparam('p1'),
            last_run_message=bindparam('p2'),
            last_run_duration_ms=bindparam('p3'),
            run_count=SchedulerTask_table.c.run_count + 1,
            fail_count=SchedulerTask_table.c.fail_count + bindparam('p4'),
        )
        if trigger_type == 'schedule':
            next_run_at = None
            if task['enabled']:
                try:
                    next_run_at = self.next_run_time(task['schedule_type'], task['schedule'], finished_at)
                except SchedulerError as exc:
                    logger.error('重算下次执行时间失败: task_id=%s error=%s', task['id'], exc)
            values['next_run_at'] = case((SchedulerTask_table.c.enabled == 1, bindparam('p5')), else_=None)
            params.append(next_run_at)
        identity = bindparam(f'p{len(params)}')
        params.append(task['id'])
        self.orm.execute_update(update(SchedulerTask_table).where(SchedulerTask_table.c.id == identity).values(**values), tuple(params))

    def _execute(self, task):
        executors = {
            "sql": self._execute_sql,
            "workflow": self._execute_workflow,
            "http": self._execute_http,
            "python": self._execute_python,
        }
        executor = executors.get(task["task_type"])
        if executor is None:
            raise SchedulerError(f"不支持的任务类型：{task['task_type']}")
        return executor(task)

    def _execute_sql(self, task):
        from models.scheduler.business_sql import execute_scheduled_sql
        return asyncio.run(execute_scheduled_sql(task))

    def _execute_workflow(self, task):
        task_config = task["config"]
        workflow_id = task_config["workflow_id"]
        service = self.workflow_service or WorkflowService()
        workflow = service.get_workflow(workflow_id)
        if not workflow:
            raise SchedulerError(f"工作流不存在（id={workflow_id}）")
        try:
            from models.manager.users import ManagerUserService
            from utils.manager_auth import manager_user_has_permission

            owner = ManagerUserService().get_user(task.get('created_by'))
            if not manager_user_has_permission(owner, 'workflow') or not service.can_edit(workflow, owner):
                raise SchedulerError('任务创建人无权执行此工作流')
            run_id = service.create_run(workflow, dict(task_config.get("input") or {}), owner['username'])
        except Exception as exc:
            raise SchedulerError(f"提交工作流失败：{exc}") from exc
        deadline = time.monotonic() + int(task["timeout_seconds"])
        state = {}
        while True:
            state = service.get_run(run_id) or {}
            if state.get("status") in ("succeeded", "failed"):
                break
            if time.monotonic() >= deadline:
                raise SchedulerError(
                    f"等待工作流完成超时（{task['timeout_seconds']} 秒），运行 id={run_id}"
                )
            time.sleep(0.5)
        if state.get("status") == "failed":
            raise SchedulerError(f"工作流执行失败：{state.get('error') or '未知错误'}（运行 id={run_id}）")
        return f"工作流执行成功（运行 id={run_id}）", {
            "run_id": run_id,
            "workflow_id": workflow_id,
            "output": _json_value(state.get("output")),
        }

    def _execute_http(self, task):
        task_config = task["config"]
        headers = dict(task_config.get("headers") or {})
        body = str(task_config.get("body") or "")
        content = None
        if body:
            content = body.encode("utf-8")
            if not any(key.lower() == "content-type" for key in headers):
                headers["Content-Type"] = "application/json" if body[:1] in "[{" else "text/plain; charset=utf-8"
        timeout = int(task["timeout_seconds"])
        started = time.monotonic()
        try:
            response = httpx.request(
                task_config["method"],
                task_config["url"],
                headers=headers,
                content=content,
                timeout=timeout,
                follow_redirects=True,
            )
        except httpx.HTTPError as exc:
            raise SchedulerError(f"接口调用失败：{exc}") from exc
        elapsed_ms = int((time.monotonic() - started) * 1000)
        text = response.text or ""
        detail = {
            "status_code": response.status_code,
            "elapsed_ms": elapsed_ms,
            "body": text[:1000],
        }
        if not 200 <= response.status_code < 300:
            raise SchedulerError(f"接口返回 {response.status_code}：{text[:300]}")
        return f"接口返回 {response.status_code}，耗时 {elapsed_ms} ms", detail

    @staticmethod
    def _read_python_output(path):
        data = Path(path).read_bytes()
        truncated = len(data) > _MAX_PYTHON_OUTPUT_BYTES
        if truncated:
            data = data[:_MAX_PYTHON_OUTPUT_BYTES]
        return data.decode("utf-8", errors="replace"), truncated

    @staticmethod
    def _stop_python_process(process):
        if process.poll() is not None:
            return
        if os.name == "nt":
            process.kill()
            return
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def _execute_python(self, task):
        """在临时目录中运行独立 Python 脚本，不继承项目运行时环境。"""
        code = task["config"]["python_code"]
        timeout = int(task["timeout_seconds"])
        with tempfile.TemporaryDirectory(prefix="jxai-scheduler-python-") as directory:
            root = Path(directory)
            script_path = root / "main.py"
            stdout_path = root / "stdout.log"
            stderr_path = root / "stderr.log"
            script_path.write_text(code, encoding="utf-8")
            safe_env = {"PATH": os.defpath, "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}
            try:
                with stdout_path.open("wb") as stdout_file, stderr_path.open("wb") as stderr_file:
                    process = subprocess.Popen(
                        [sys.executable, "-I", "-u", str(script_path)],
                        cwd=directory,
                        env=safe_env,
                        stdin=subprocess.DEVNULL,
                        stdout=stdout_file,
                        stderr=stderr_file,
                        start_new_session=os.name != "nt",
                    )
                    try:
                        return_code = process.wait(timeout=timeout)
                    except subprocess.TimeoutExpired:
                        self._stop_python_process(process)
                        return_code = process.wait()
                        timed_out = True
                    else:
                        timed_out = False
            except OSError as exc:
                raise SchedulerError(f"启动 Python 解释器失败：{exc}") from exc
            stdout, stdout_truncated = self._read_python_output(stdout_path)
            stderr, stderr_truncated = self._read_python_output(stderr_path)
        if timed_out:
            raise SchedulerError(f"Python 脚本执行超时（{timeout} 秒）")
        detail = {
            "exit_code": int(return_code),
            "stdout": stdout,
            "stderr": stderr,
        }
        if stdout_truncated:
            detail["stdout_truncated"] = True
        if stderr_truncated:
            detail["stderr_truncated"] = True
        if return_code != 0:
            output = (stderr.strip() or stdout.strip() or "无错误输出")[:500]
            raise SchedulerError(f"Python 脚本执行失败（退出码 {return_code}）：{output}")
        return f"Python 脚本执行成功，退出码 {return_code}", detail

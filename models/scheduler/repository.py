"""Persistence and read-model operations for scheduled tasks."""

from models.storage.expressions import date_offset
from models.scheduler.entities import SchedulerTask, SchedulerRun

import json
import logging
from datetime import datetime

from config import config
from models.scheduler.definitions import (
    SchedulerError, describe_schedule, normalize_config, normalize_schedule, normalize_task_input,
    _normalize_time, _parse_cron_field, _cron_day_matches, parse_cron, _next_cron_time,
    next_run_time, _json_value,
)


from sqlalchemy import select, insert, update, delete, func, and_, or_, case, bindparam


SchedulerRun_table = SchedulerRun.__table__

SchedulerTask_table = SchedulerTask.__table__

logger = logging.getLogger(__name__)
TASK_TABLE = "myai_scheduler_task"
RUN_TABLE = "myai_scheduler_run"
_MAX_RUN_PAGE_SIZE = 200
_STALE_RUNNING_HOURS = 6
_PUBLIC_TASK_FIELDS = (
    "id", "task_name", "task_type", "schedule_type", "timeout_seconds", "retry_times",
    "retry_interval_seconds", "enabled", "last_run_at", "next_run_at", "last_run_status",
    "last_run_message", "last_run_duration_ms", "run_count", "fail_count", "created_by",
)
_PUBLIC_RUN_FIELDS = (
    "id", "task_id", "task_name", "task_type", "trigger_type", "status", "started_at",
    "finished_at", "duration_ms", "message", "triggered_by",
)


class SchedulerRepositoryMixin:
    def init_tables(self):
        if not self.orm.ensure_table_exists(SchedulerTask, SchedulerRun):
            raise RuntimeError("初始化业务表失败")

    # ---------------- 任务读写 ----------------

    @staticmethod
    def _serialize_datetime(value):
        if isinstance(value, datetime):
            return value.isoformat(sep=" ")
        return value

    @staticmethod
    def _load_json(value, default):
        if isinstance(value, str):
            try:
                return json.loads(value)
            except (TypeError, json.JSONDecodeError):
                return default
        return value if isinstance(value, dict) else default

    @classmethod
    def _serialize_task(cls, row):
        result = {key: row.get(key) for key in _PUBLIC_TASK_FIELDS if key in row}
        for key in ("last_run_at", "next_run_at"):
            if result.get(key) is not None:
                result[key] = cls._serialize_datetime(result[key])
        result["enabled"] = bool(result.get("enabled"))
        result["config"] = cls._load_json(row.get("config_json"), {})
        result["schedule"] = cls._load_json(row.get("schedule_json"), {})
        result["schedule_text"] = cls.describe_schedule(result.get("schedule_type"), result["schedule"])
        result["config_text"] = cls.describe_config(result.get("task_type"), result["config"])
        return result

    @classmethod
    def describe_config(cls, task_type, task_config):
        """列表里展示的执行内容摘要。"""
        task_config = task_config if isinstance(task_config, dict) else {}
        if task_type == "sql":
            sql_text = " ".join(str(task_config.get("sql_text", "")).split())
            target = "MySQL"
            return f"{target} · {sql_text[:60]}{'…' if len(sql_text) > 60 else ''}"
        if task_type == "workflow":
            return f"工作流 #{task_config.get('workflow_id')}"
        if task_type == "http":
            return f"{task_config.get('method', 'GET')} {task_config.get('url', '')}"
        if task_type == "python":
            return "Python 脚本（独立进程）"
        return ""

    @classmethod
    def _serialize_run(cls, row, with_detail=False):
        result = {key: row.get(key) for key in _PUBLIC_RUN_FIELDS if key in row}
        for key in ("started_at", "finished_at"):
            if result.get(key) is not None:
                result[key] = cls._serialize_datetime(result[key])
        if with_detail:
            result["detail"] = row.get("detail") or ""
        return result

    def _mysql_error_message(self, prefix):
        error = getattr(self.orm, "last_error", None)
        return f"{prefix}: {error}" if error else prefix

    def _database_now(self):
        rows = self.orm.execute_query(select(func.current_timestamp().label('current_time_value'))) or []
        if not rows or not rows[0].get("current_time_value"):
            raise RuntimeError(self._mysql_error_message("获取数据库时间失败"))
        return rows[0]["current_time_value"]

    def list_tasks(self, owner_username=None):
        statement = select(*SchedulerTask_table.c)
        if owner_username:
            statement = statement.where(SchedulerTask_table.c.created_by == owner_username)
        rows = self.orm.execute_query(
            statement.order_by(
                SchedulerTask_table.c.enabled.desc(),
                func.coalesce(SchedulerTask_table.c.next_run_at, '9999-12-31 23:59:59'),
                SchedulerTask_table.c.id.desc(),
            ),
        )
        if rows is None:
            raise RuntimeError(self._mysql_error_message('读取定时任务失败'))
        return [self._serialize_task(row) for row in rows]

    def get_task(self, task_id):
        rows = self.orm.execute_query(
            select(*SchedulerTask_table.c).select_from(SchedulerTask_table).where((SchedulerTask_table.c.id == bindparam('p0'))).limit(1), (int(task_id),)
        ) or []
        return self._serialize_task(rows[0]) if rows else None

    def list_due_tasks(self):
        rows = self.orm.execute_query(
            select(*SchedulerTask_table.c).select_from(SchedulerTask_table).where(and_(and_((SchedulerTask_table.c.enabled == 1), (or_((SchedulerTask_table.c.last_run_status != 'running'), (SchedulerTask_table.c.updated_at < date_offset(func.current_timestamp(), -_STALE_RUNNING_HOURS, 'HOUR'))))), (or_(SchedulerTask_table.c.next_run_at.is_(None), (SchedulerTask_table.c.next_run_at <= func.current_timestamp()))))).order_by(func.coalesce(SchedulerTask_table.c.next_run_at, func.current_timestamp()).asc(), SchedulerTask_table.c.id.asc()).limit(10)
        )
        if rows is None:
            raise RuntimeError(self._mysql_error_message("读取待执行定时任务失败"))
        return [self._serialize_task(row) for row in rows]

    def create_task(self, created_by, **kwargs):
        data = self.normalize_task_input(**kwargs)
        next_run_at = self._database_now()
        next_run_at = self.next_run_time(data["schedule_type"], data["schedule"], next_run_at) if data["enabled"] else None
        task_id = self.orm.execute_insert(
            insert(SchedulerTask_table).values(task_name=bindparam('p0'), task_type=bindparam('p1'), config_json=bindparam('p2'), schedule_type=bindparam('p3'), schedule_json=bindparam('p4'), timeout_seconds=bindparam('p5'), retry_times=bindparam('p6'), retry_interval_seconds=bindparam('p7'), enabled=bindparam('p8'), next_run_at=bindparam('p9'), created_by=bindparam('p10')),
            (
                data["task_name"], data["task_type"], json.dumps(data["config"], ensure_ascii=False),
                data["schedule_type"], json.dumps(data["schedule"], ensure_ascii=False),
                data["timeout_seconds"], data["retry_times"], data["retry_interval_seconds"],
                int(data["enabled"]), next_run_at, created_by,
            ),
        )
        if not task_id:
            raise RuntimeError(self._mysql_error_message("新增定时任务失败"))
        return self.get_task(task_id)

    def update_task(self, task_id, **kwargs):
        data = self.normalize_task_input(**kwargs)
        next_run_at = self._database_now()
        next_run_at = self.next_run_time(data["schedule_type"], data["schedule"], next_run_at) if data["enabled"] else None
        affected = self.orm.execute_update(
            update(SchedulerTask_table).values(task_name=bindparam('p0'), task_type=bindparam('p1'), config_json=bindparam('p2'), schedule_type=bindparam('p3'), schedule_json=bindparam('p4'), timeout_seconds=bindparam('p5'), retry_times=bindparam('p6'), retry_interval_seconds=bindparam('p7'), enabled=bindparam('p8'), next_run_at=bindparam('p9'), last_run_status='idle', last_run_message='', last_run_duration_ms=0).where((SchedulerTask_table.c.id == bindparam('p10'))),
            (
                data["task_name"], data["task_type"], json.dumps(data["config"], ensure_ascii=False),
                data["schedule_type"], json.dumps(data["schedule"], ensure_ascii=False),
                data["timeout_seconds"], data["retry_times"], data["retry_interval_seconds"],
                int(data["enabled"]), next_run_at, int(task_id),
            ),
        )
        if not affected:
            if self.orm.last_error:
                raise RuntimeError(self._mysql_error_message("更新定时任务失败"))
            return None
        return self.get_task(task_id)

    def set_task_enabled(self, task_id, enabled):
        task = self.get_task(task_id)
        if not task:
            return None
        enabled = bool(enabled)
        next_run_at = None
        if enabled:
            next_run_at = self.next_run_time(task["schedule_type"], task["schedule"], self._database_now())
        affected = self.orm.execute_update(
            update(SchedulerTask_table).values(enabled=bindparam('p0'), next_run_at=bindparam('p1')).where((SchedulerTask_table.c.id == bindparam('p2'))),
            (int(enabled), next_run_at, int(task_id)),
        )
        if not affected and self.orm.last_error:
            raise RuntimeError(self._mysql_error_message("更新定时任务状态失败"))
        return self.get_task(task_id)

    def delete_task(self, task_id):
        affected = self.orm.execute_update(
            delete(SchedulerTask_table).where((SchedulerTask_table.c.id == bindparam('p0'))), (int(task_id),)
        )
        if not affected and self.orm.last_error:
            raise RuntimeError(self._mysql_error_message("删除定时任务失败"))
        if affected:
            self.orm.execute_update(delete(SchedulerRun_table).where((SchedulerRun_table.c.task_id == bindparam('p0'))), (int(task_id),))
        return bool(affected)

    # ---------------- 运行记录 ----------------

    def count_runs(self, task_id):
        rows = self.orm.execute_query(
            select(func.count().label('total')).select_from(SchedulerRun_table).where(SchedulerRun_table.c.task_id == bindparam('p0')),
            (int(task_id),),
        )
        if rows is None:
            raise RuntimeError(self._mysql_error_message("读取调度运行记录总数失败"))
        return int(rows[0]['total'])

    def list_runs(self, task_id, limit=20, offset=0):
        limit = max(1, min(int(limit), _MAX_RUN_PAGE_SIZE))
        offset = max(0, int(offset))
        rows = self.orm.execute_query(
            select(*SchedulerRun_table.c).select_from(SchedulerRun_table).where((SchedulerRun_table.c.task_id == bindparam('p0'))).order_by(SchedulerRun_table.c.id.desc()).limit(bindparam('p1')).offset(bindparam('p2')),
            (int(task_id), limit, offset),
        )
        if rows is None:
            raise RuntimeError(self._mysql_error_message("读取调度运行记录失败"))
        return [self._serialize_run(row) for row in rows]

    def get_run(self, run_id):
        rows = self.orm.execute_query(
            select(*SchedulerRun_table.c).select_from(SchedulerRun_table).where((SchedulerRun_table.c.id == bindparam('p0'))).limit(1), (int(run_id),)
        ) or []
        return self._serialize_run(rows[0], with_detail=True) if rows else None

    def summary(self, owner_username=None, *, by_task=False):
        statement = select(
            func.count().label('total_count'),
            func.coalesce(func.sum(case((SchedulerRun_table.c.status == 'success', 1), else_=0)), 0).label(
                'success_count',
            ),
            func.coalesce(func.sum(case((SchedulerRun_table.c.status == 'failed', 1), else_=0)), 0).label(
                'failed_count',
            ),
            func.coalesce(func.sum(case((SchedulerRun_table.c.status == 'running', 1), else_=0)), 0).label(
                'running_count',
            ),
        ).select_from(
            SchedulerRun_table,
        ).join(
            SchedulerTask_table,
            SchedulerTask_table.c.id == SchedulerRun_table.c.task_id,
        ).where(
            SchedulerRun_table.c.started_at >= func.current_date(),
        )
        if owner_username:
            statement = statement.where(SchedulerTask_table.c.created_by == owner_username)
        if by_task:
            statement = statement.add_columns(SchedulerRun_table.c.task_id).group_by(SchedulerRun_table.c.task_id)
        rows = self.orm.execute_query(statement)
        if rows is None:
            raise RuntimeError(self._mysql_error_message('读取调度任务统计失败'))
        fields = {'today_total': 'total_count', 'today_success': 'success_count', 'today_failed': 'failed_count', 'today_running': 'running_count'}
        summary = {key: sum(int(row.get(column) or 0) for row in rows) for key, column in fields.items()}
        if by_task:
            summary['by_task'] = {
                row['task_id']: {key: int(row[column] or 0) for key, column in fields.items()}
                for row in rows
            }
        return summary

    def prune_runs(self):
        days = max(1, int(config.SCHEDULER_RUN_RETENTION_DAYS))
        with self.orm.transaction():
            rows = self.orm.execute_query(
                select(SchedulerRun_table.c.id).where(
                    SchedulerRun_table.c.started_at < date_offset(func.current_timestamp(), -days),
                ).order_by(
                    SchedulerRun_table.c.id,
                ).limit(
                    2000,
                ).with_for_update(),
            )
            ids = [row['id'] for row in rows]
            affected = self.orm.execute_update(delete(SchedulerRun_table).where(SchedulerRun_table.c.id.in_(ids))) if ids else 0
        return int(affected or 0)

    def preview_schedule(self, schedule_type, schedule, count=3):
        """给编辑界面用的「接下来几次执行时间」预览。"""
        count = max(1, min(int(count), 10))
        normalized = self.normalize_schedule(schedule_type, schedule)
        cursor = self._database_now()
        times = []
        for _ in range(count):
            cursor = self.next_run_time(str(schedule_type).strip().lower(), normalized, cursor)
            times.append(self._serialize_datetime(cursor))
        return times

    # ---------------- 抢占与提交 ----------------



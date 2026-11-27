"""Persistence and scheduling for data integration strategies."""

from models.data_integration.entities import IntegrationStrategy

import calendar
import logging
import os
import threading
from datetime import date, datetime, time as datetime_time, timedelta
from time import monotonic

from config import config
from models.data_integration.validation import DataIntegrationError


from sqlalchemy import select, insert, update, delete, func, and_, or_, case, bindparam


from models.storage.expressions import date_offset
from models.scheduler.strategy_overview import record_strategy_run
from models.scheduler.strategy_queue import enqueue, finish, is_active
from models.wichat.memory import AbaoMemoryService


IntegrationStrategy_table = IntegrationStrategy.__table__

logger = logging.getLogger(__name__)
STRATEGY_TABLE = "myai_data_integration_strategy"
_PUBLIC_STRATEGY_FIELDS = (
    "id", "strategy_name", "source_db", "source_table", "target_db", "target_table",
    "source_data_source_id", "target_data_source_id",
    "source_where", "delete_before_write", "delete_where", "schedule_type",
    "poll_interval_minutes", "daily_time", "month_day", "enabled", "last_run_at", "next_run_at",
    "last_run_status", "last_run_message", "last_selected_rows", "last_written_rows",
    "last_deleted_rows", "last_failed_rows", "last_run_duration_ms", "created_by", "created_at", "updated_at",
)


class IntegrationStrategyMixin:
    def init_strategy_table(self):
        if not self.orm.ensure_table_exists(IntegrationStrategy):
            raise RuntimeError("初始化业务表失败")

    @staticmethod
    def _serialize_datetime(value):
        if isinstance(value, datetime):
            return value.isoformat(sep=" ")
        if isinstance(value, (date, datetime_time)):
            return value.isoformat()
        if isinstance(value, timedelta):
            total_seconds = int(value.total_seconds())
            hours, remainder = divmod(total_seconds, 3600)
            minutes, seconds = divmod(remainder, 60)
            return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
        return value

    @classmethod
    def _serialize_strategy(cls, row):
        result = {key: row.get(key) for key in _PUBLIC_STRATEGY_FIELDS if key in row}
        for key in ("last_run_at", "next_run_at", "daily_time", "created_at", "updated_at"):
            if result.get(key) is not None:
                result[key] = cls._serialize_datetime(result[key])
        result["enabled"] = bool(result.get("enabled"))
        result["delete_before_write"] = bool(result.get("delete_before_write"))
        return result
    def list_strategies(self, owner_username=None):
        statement = select(*IntegrationStrategy_table.c)
        if owner_username:
            statement = statement.where(IntegrationStrategy_table.c.created_by == owner_username)
        rows = self.orm.execute_query(
            statement.order_by(
                IntegrationStrategy_table.c.enabled.desc(),
                func.coalesce(IntegrationStrategy_table.c.next_run_at, '9999-12-31 23:59:59'),
                IntegrationStrategy_table.c.id.desc(),
            ),
        )
        if rows is None:
            raise RuntimeError(self._mysql_error_message('读取数据集成策略失败'))
        return [self._serialize_strategy(row) for row in rows]

    def list_due_strategies(self):
        rows = self.orm.execute_query(
            select(*IntegrationStrategy_table.c).select_from(IntegrationStrategy_table).where(and_(and_((IntegrationStrategy_table.c.enabled == 1), (or_((IntegrationStrategy_table.c.last_run_status != 'running'), (IntegrationStrategy_table.c.updated_at < date_offset(func.current_timestamp(), -6, 'HOUR'))))), (or_(IntegrationStrategy_table.c.next_run_at.is_(None), (IntegrationStrategy_table.c.next_run_at <= func.current_timestamp()))))).order_by(func.coalesce(IntegrationStrategy_table.c.next_run_at, func.current_timestamp()).asc(), IntegrationStrategy_table.c.id.asc()).limit(10)
        )
        if rows is None:
            raise RuntimeError(self._error(self.orm, "读取待执行数据集成策略失败"))
        return [self._serialize_strategy(row) for row in rows]

    def get_strategy(self, strategy_id):
        rows = self.orm.execute_query(
            select(*IntegrationStrategy_table.c).select_from(IntegrationStrategy_table).where((IntegrationStrategy_table.c.id == bindparam('p0'))).limit(1), (strategy_id,)
        ) or []
        return self._serialize_strategy(rows[0]) if rows else None

    def _database_now(self):
        rows = self.orm.execute_query(select(func.current_timestamp().label('current_time_value'))) or []
        if not rows or not rows[0].get("current_time_value"):
            raise RuntimeError(self._error(self.orm, "获取数据库时间失败"))
        return rows[0]["current_time_value"]

    @staticmethod
    def _next_run_at(current_time, schedule):
        if schedule["schedule_type"] == "polling":
            return current_time + timedelta(minutes=schedule["poll_interval_minutes"])
        hour, minute, second = (int(part) for part in schedule["daily_time"].split(":"))
        if schedule["schedule_type"] == "monthly":
            year, month = current_time.year, current_time.month
            for _ in range(24):
                if schedule["month_day"] <= calendar.monthrange(year, month)[1]:
                    candidate = datetime(year, month, schedule["month_day"], hour, minute, second)
                    if candidate > current_time:
                        return candidate
                month += 1
                if month > 12:
                    year, month = year + 1, 1
            raise DataIntegrationError("无法计算下次月度执行时间")
        next_run = current_time.replace(hour=hour, minute=minute, second=second, microsecond=0)
        return next_run if next_run > current_time else next_run + timedelta(days=1)

    def create_strategy(self, created_by, **kwargs):
        from models.data_integration.business import bound_integration, integration_owner
        with bound_integration(kwargs, integration_owner(created_by)) as (service, data):
            service._preflight_integration(data)
        next_run_at = self._next_run_at(self._database_now(), data) if data["enabled"] else None
        strategy_id = self.orm.execute_insert(
            insert(IntegrationStrategy_table).values(strategy_name=bindparam('p0'), source_db=bindparam('p1'), source_table=bindparam('p2'), target_db=bindparam('p3'), target_table=bindparam('p4'), source_where=bindparam('p5'), delete_before_write=bindparam('p6'), delete_where=bindparam('p7'), schedule_type=bindparam('p8'), poll_interval_minutes=bindparam('p9'), daily_time=bindparam('p10'), month_day=bindparam('p11'), enabled=bindparam('p12'), next_run_at=bindparam('p13'), created_by=bindparam('p14'), source_data_source_id=bindparam('p15'), target_data_source_id=bindparam('p16')),
            (
                data["strategy_name"], data["source_db"], data["source_table"], data["target_db"],
                data["target_table"], data["source_where"], int(data["delete_before_write"]),
                data["delete_where"], data["schedule_type"], data["poll_interval_minutes"],
                datetime_time.fromisoformat(data["daily_time"]) if data["daily_time"] else None, data["month_day"], int(data["enabled"]), next_run_at, created_by, data["source_data_source_id"], data["target_data_source_id"],
            ),
        )
        if not strategy_id:
            raise RuntimeError(self._error(self.orm, "新增数据集成策略失败"))
        return self.get_strategy(strategy_id)

    def update_strategy(self, strategy_id, *, actor=None, **kwargs):
        from models.data_integration.business import bound_integration, integration_owner
        strategy = self.get_strategy(strategy_id)
        if not strategy or strategy['last_run_status'] == 'running':
            return None
        with bound_integration(kwargs, integration_owner(strategy['created_by']), actor=actor) as (service, data):
            service._preflight_integration(data)
        next_run_at = self._next_run_at(self._database_now(), data) if data["enabled"] else None
        affected = self.orm.execute_update(
            update(IntegrationStrategy_table).values(strategy_name=bindparam('p0'), source_db=bindparam('p1'), source_table=bindparam('p2'), target_db=bindparam('p3'), target_table=bindparam('p4'), source_where=bindparam('p5'), delete_before_write=bindparam('p6'), delete_where=bindparam('p7'), schedule_type=bindparam('p8'), poll_interval_minutes=bindparam('p9'), daily_time=bindparam('p10'), month_day=bindparam('p11'), enabled=bindparam('p12'), last_run_status='idle', last_run_message='', last_selected_rows=0, last_written_rows=0, last_deleted_rows=0, last_failed_rows=0, next_run_at=bindparam('p13'), source_data_source_id=bindparam('p15'), target_data_source_id=bindparam('p16')).where(
                IntegrationStrategy_table.c.id == bindparam('p14'),
                IntegrationStrategy_table.c.last_run_status != 'running',
            ),
            (
                data["strategy_name"], data["source_db"], data["source_table"], data["target_db"],
                data["target_table"], data["source_where"], int(data["delete_before_write"]),
                data["delete_where"], data["schedule_type"], data["poll_interval_minutes"],
                datetime_time.fromisoformat(data["daily_time"]) if data["daily_time"] else None, data["month_day"], int(data["enabled"]), next_run_at, strategy_id, data["source_data_source_id"], data["target_data_source_id"],
            ),
        )
        if not affected:
            if self.orm.last_error:
                raise RuntimeError(self._error(self.orm, "更新数据集成策略失败"))
            return None
        return self.get_strategy(strategy_id)

    def delete_strategy(self, strategy_id):
        affected = self.orm.execute_update(
            delete(IntegrationStrategy_table).where(
                IntegrationStrategy_table.c.id == bindparam('p0'),
                IntegrationStrategy_table.c.last_run_status != 'running',
            ), (strategy_id,)
        )
        if not affected and self.orm.last_error:
            raise RuntimeError(self._error(self.orm, "删除数据集成策略失败"))
        return bool(affected)

    def _record_strategy_result(self, strategy, result, run_at, trigger_type="schedule", *, duration_ms=None):
        next_run_at = self._next_run_at(run_at, strategy)
        status = "success" if result["success"] else "failed"
        message = str(result.get("message", ""))[:1000]
        affected = self.orm.execute_update(
            update(IntegrationStrategy_table).values(last_run_at=bindparam('p0'), next_run_at=case(((IntegrationStrategy_table.c.enabled == 1), bindparam('p1')), else_=None), last_run_status=bindparam('p2'), last_run_message=bindparam('p3'), last_selected_rows=bindparam('p4'), last_written_rows=bindparam('p5'), last_deleted_rows=bindparam('p6'), last_failed_rows=bindparam('p7'), last_run_duration_ms=bindparam('p8')).where((IntegrationStrategy_table.c.id == bindparam('p9'))),
            (
                run_at, next_run_at, status, message,
                result.get("selected_rows", 0), result.get("written_rows", 0),
                result.get("deleted_rows", 0), result.get("failed_rows", 0), duration_ms, strategy["id"],
            ),
        )

        if not affected and not self.get_strategy(strategy["id"]):
            return
        record_strategy_run(
            self.orm, "data_integration", strategy["id"], trigger_type, status,
            run_at, message, duration_ms=duration_ms,
        )

    def _claim_due_strategy(self, strategy_id):
        available = ((IntegrationStrategy_table.c.last_run_status != 'running')
                     if os.getenv('MYAI_PROCESS_ROLE') == 'scheduler' else
                     or_((IntegrationStrategy_table.c.last_run_status != 'running'),
                         (IntegrationStrategy_table.c.updated_at < date_offset(func.current_timestamp(), -6, 'HOUR'))))
        affected = self.orm.execute_update(
            update(IntegrationStrategy_table).values(last_run_status='running', last_run_message='执行中').where(and_(and_(and_((IntegrationStrategy_table.c.id == bindparam('p0')), (IntegrationStrategy_table.c.enabled == 1)), (or_(IntegrationStrategy_table.c.next_run_at.is_(None), (IntegrationStrategy_table.c.next_run_at <= func.current_timestamp())))), available)),
            (strategy_id,),
        )
        return bool(affected) and not self.orm.last_error

    def _claim_manual_strategy(self, strategy_id):
        affected = self.orm.execute_update(
            update(IntegrationStrategy_table).values(
                last_run_status='running', last_run_message='执行中',
            ).where(
                IntegrationStrategy_table.c.id == bindparam('p0'),
                IntegrationStrategy_table.c.last_run_status != 'running',
            ),
            (strategy_id,),
        )
        if self.orm.last_error:
            raise RuntimeError(self._error(self.orm, "认领数据集成策略失败"))
        return bool(affected)

    def run_strategy(self, strategy_id, job_claim=None, *, trigger_type=None):
        trigger_type = trigger_type or ("schedule" if job_claim else "manual")
        strategy = None
        started_at = None
        monotonic_start = monotonic()
        try:
            strategy = self.get_strategy(strategy_id)
            if not strategy:
                return {"success": False, "status": "failed", "message": "策略不存在"}
            if job_claim and not is_active(self.orm, *job_claim):
                return {"success": False, "status": "failed", "message": "任务认领已失效"}
            started_at = self._database_now()
            from models.data_integration.business import execute_integration, integration_owner
            result = execute_integration(strategy, integration_owner(strategy['created_by']))
            if not self._record_claimed_result(
                strategy, result, started_at, job_claim, trigger_type,
                int((monotonic() - monotonic_start) * 1000),
            ):
                return {"success": False, "status": "failed", "message": "任务认领已失效"}
            return {"status": "completed", **result}
        except Exception as exc:
            logger.exception("执行数据集成策略失败: strategy_id=%s", strategy_id)
            if strategy:
                failure = {
                    "success": False, "selected_rows": 0, "written_rows": 0,
                    "deleted_rows": 0, "failed_rows": 1, "message": str(exc),
                }
                try:
                    self._record_claimed_result(
                        strategy, failure, started_at or datetime.now(), job_claim, trigger_type,
                        int((monotonic() - monotonic_start) * 1000),
                    )
                except Exception:
                    logger.exception("记录数据集成策略失败状态失败: strategy_id=%s", strategy_id)
            return {"success": False, "status": "failed", "message": str(exc)}

    def _record_claimed_result(self, strategy, result, run_at, job_claim, trigger_type, duration_ms):
        with self.orm.transaction():
            if job_claim and not finish(self.orm, *job_claim, result['success']):
                return False
            self._record_strategy_result(strategy, result, run_at, trigger_type, duration_ms=duration_ms)
            if not result.get('success'):
                owner = strategy.get('created_by')
                if owner and owner != 'scheduler':
                    AbaoMemoryService.enqueue_in_session(self.orm._local.session,
                        f"integration:{strategy['id']}:{run_at}:{owner}", owner, 'scheduler_failed',
                        {'title': f"数据集成失败：{str(strategy.get('strategy_name') or '未命名策略')[:100]}",
                         'reason': '数据集成执行失败，请打开数据管理查看运行详情。'})
        return True

    @staticmethod
    def _error(client, prefix):
        error = getattr(client, "last_error", None)
        return f"{prefix}: {error}" if error else prefix

    @classmethod
    def start_scheduler(cls):
        with cls._scheduler_guard:
            if cls._scheduler_thread is not None and cls._scheduler_thread.is_alive():
                return
            stop_event = threading.Event()
            thread = threading.Thread(
                target=cls._scheduler_loop,
                args=(stop_event,),
                name="jxai-data-integration-scheduler",
                daemon=True,
            )
            cls._scheduler_stop_event = stop_event
            cls._scheduler_thread = thread
            cls._scheduler_started = True
            try:
                thread.start()
            except Exception:
                cls._scheduler_thread = None
                cls._scheduler_stop_event = None
                cls._scheduler_started = False
                raise
            logger.info("数据集成定时任务已启动")

    @classmethod
    def _scheduler_loop(cls, stop_event):
        thread = threading.current_thread()
        try:
            service = cls()
            poll_seconds = max(1, int(config.DATA_INTEGRATION_SCHEDULER_POLL_SECONDS))
            while not stop_event.is_set():
                try:
                    for strategy in service.list_due_strategies():
                        if stop_event.is_set():
                            break
                        if os.getenv('MYAI_PROCESS_ROLE') == 'scheduler':
                            with service.orm.transaction():
                                if service._claim_due_strategy(strategy["id"]):
                                    enqueue(service.orm, 'integration', strategy["id"])
                            continue
                        if not service._claim_due_strategy(strategy["id"]):
                            continue
                        result = service.run_strategy(strategy["id"], trigger_type="schedule")
                        if not result.get("success"):
                            logger.warning(
                                "数据集成策略执行失败: strategy_id=%s message=%s",
                                strategy["id"], result.get("message"),
                            )
                except Exception:
                    logger.exception("数据集成定时任务轮询失败")
                stop_event.wait(poll_seconds)
        finally:
            cls._finish_scheduler(thread)

    @classmethod
    def stop_scheduler(cls):
        with cls._scheduler_guard:
            stop_event = cls._scheduler_stop_event
            thread = cls._scheduler_thread
            if stop_event is not None:
                stop_event.set()
        if thread is not None and thread is not threading.current_thread():
            thread.join()

    @classmethod
    def _finish_scheduler(cls, thread):
        with cls._scheduler_guard:
            if cls._scheduler_thread is thread:
                cls._scheduler_thread = None
                cls._scheduler_stop_event = None
                cls._scheduler_started = False


"""定时调度：把 SQL / 工作流 / HTTP 接口配置成周期任务，并记录每次执行历史。

任务表保存 next_run_at，后台线程每
SCHEDULER_POLL_SECONDS 秒取一批到期任务，用一条原子 UPDATE 抢占（last_run_status='running'）
后交给线程池执行，执行完写回 last_run_* 并重算 next_run_at。抢占是有条件的 UPDATE，
gunicorn 多 worker 同时轮询时同一任务只会被一个 worker 领走。
"""

import logging
import threading
import time

import httpx

from client.mysql_client import MySQLClient
from client.orm_client import ORMClient
from config import config
from models.scheduler.definitions import (
    SchedulerError,
    _normalize_time,
    _parse_cron_field,
    _cron_day_matches,
    parse_cron,
    _next_cron_time,
    next_run_time,
    describe_schedule,
    normalize_config,
    normalize_schedule,
    normalize_task_input,
)
from models.scheduler.repository import SchedulerRepositoryMixin, RUN_TABLE, TASK_TABLE
from models.scheduler.execution import SchedulerExecutionMixin
from models.scheduler.strategy_overview import prune_strategy_runs


logger = logging.getLogger(__name__)

class SchedulerService(SchedulerRepositoryMixin, SchedulerExecutionMixin):
    """管理台「定时调度」任务与运行记录的读写、调度与执行。"""

    _scheduler_guard = threading.Lock()
    _scheduler_started = False
    _scheduler_stop_event = None
    _scheduler_thread = None
    _executor = None
    _executor_lock = threading.Lock()

    def __init__(self, mysql_client=None, workflow_service=None, orm_client=None):
        self.mysql_client = mysql_client or MySQLClient()
        self.orm = orm_client or ORMClient()
        self.workflow_service = workflow_service

    def _execute_http(self, task):
        from models.scheduler import execution as execution_module
        execution_module.httpx = httpx
        return super()._execute_http(task)

    # 规则校验位于 models.scheduler.definitions；这里保留类级兼容入口。
    _normalize_time = staticmethod(_normalize_time)
    _parse_cron_field = staticmethod(_parse_cron_field)
    _cron_day_matches = staticmethod(_cron_day_matches)
    parse_cron = staticmethod(parse_cron)
    _next_cron_time = staticmethod(_next_cron_time)
    next_run_time = staticmethod(next_run_time)
    describe_schedule = staticmethod(describe_schedule)
    normalize_config = staticmethod(normalize_config)
    normalize_schedule = staticmethod(normalize_schedule)
    normalize_task_input = staticmethod(normalize_task_input)

    @classmethod
    def start_scheduler(cls):
        with cls._scheduler_guard:
            if cls._scheduler_thread is not None and cls._scheduler_thread.is_alive():
                return
            stop_event = threading.Event()
            thread = threading.Thread(
                target=cls._scheduler_loop,
                args=(stop_event,),
                name="jxai-scheduler",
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
            logger.info("定时调度后台轮询已启动")

    @classmethod
    def _scheduler_loop(cls, stop_event):
        thread = threading.current_thread()
        try:
            service = cls()
            poll_seconds = max(1, int(config.SCHEDULER_POLL_SECONDS))
            last_prune = time.monotonic()
            while not stop_event.is_set():
                try:
                    service.dispatch_due_tasks()
                except Exception:
                    logger.exception("定时调度轮询失败")
                if time.monotonic() - last_prune >= 3600:
                    last_prune = time.monotonic()
                    try:
                        service.prune_runs()
                        prune_strategy_runs(service.orm, max(1, int(config.SCHEDULER_RUN_RETENTION_DAYS)))
                    except Exception:
                        logger.exception("清理过期调度运行记录失败")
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
        cls.shutdown_executor()

    @classmethod
    def shutdown_executor(cls):
        with cls._executor_lock:
            executor = cls._executor
            cls._executor = None
        if executor is not None:
            executor.shutdown(wait=True)

    @classmethod
    def _finish_scheduler(cls, thread):
        with cls._scheduler_guard:
            if cls._scheduler_thread is thread:
                cls._scheduler_thread = None
                cls._scheduler_stop_event = None
                cls._scheduler_started = False


def start_scheduler_scheduler():
    SchedulerService.start_scheduler()

"""Run the existing background lifecycles outside Gunicorn workers."""

import asyncio
import logging
import os
import signal
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime

from run import app_lifespan, preload_clients
from agent.agent_studio.scenario_worker import run_scenario_jobs
from config import config
from models.workflow.service import WorkflowService
from utils.async_boundary import run_sync_complete

logger = logging.getLogger(__name__)
JOB_OWNER_ID = f'job-{os.getpid()}-{uuid.uuid4().hex[:8]}'


@asynccontextmanager
async def _job_executor(**options):
    executor = ThreadPoolExecutor(**options)
    try:
        yield executor
    finally:
        await run_sync_complete(executor.shutdown)


def _execute_scheduler_job(service, task):
    try:
        return service.execute_run(*task)
    except Exception as exc:
        logger.exception('定时调度 Job 执行异常: run_id=%s', task[1])
        service.fail_claimed_run(task[0], task[1], task[2], task[3],
                                 f'工作进程执行异常：{type(exc).__name__}')


async def run_scheduler_jobs(stopping):
    from models.scheduler.service import SchedulerService

    service = await run_sync_complete(SchedulerService)
    owner_id = JOB_OWNER_ID
    await run_sync_complete(service.recover_abandoned_runs, owner_id)
    limit = max(1, int(config.SCHEDULER_MAX_WORKERS))
    async with _job_executor(max_workers=limit, thread_name_prefix='jxai-scheduler-job') as executor:
        active = set()
        next_lease_check = 0
        while not stopping.is_set():
            if time.monotonic() >= next_lease_check:
                await run_sync_complete(service.heartbeat_owned_runs, owner_id)
                await run_sync_complete(service.recover_abandoned_runs, owner_id)
                next_lease_check = time.monotonic() + 5
            for future in tuple(active):
                if future.done():
                    active.remove(future)
                    future.result()
            while len(active) < limit:
                try:
                    task = await run_sync_complete(service.claim_queued_run, owner_id)
                except Exception:
                    logger.exception('领取定时调度任务失败')
                    break
                if task is None:
                    break
                active.add(executor.submit(_execute_scheduler_job, service, task))
            try:
                await asyncio.wait_for(stopping.wait(), timeout=1)
            except asyncio.TimeoutError:
                pass


def _strategy_service(kind):
    if kind == 'integration':
        from models.data_integration.service import DataIntegrationService
        return DataIntegrationService()
    raise ValueError(f'未知周期策略类型: {kind}')


def _fail_strategy_job(job, message, expired=False):
    from models.scheduler.strategy_queue import expire, finish

    job_id, kind, strategy_id, token = job
    service = _strategy_service(kind.removeprefix('manual_'))
    strategy = service.get_strategy(strategy_id)
    with service.orm.transaction():
        if not (expire(service.orm, job_id, token) if expired else
                finish(service.orm, job_id, token, False)):
            return
        if strategy:
            service._record_strategy_result(strategy, {
                'success': False, 'message': message, 'selected_rows': 0,
                'written_rows': 0, 'deleted_rows': 0, 'failed_rows': 1,
            }, datetime.now(), trigger_type='manual' if kind.startswith('manual_') else 'schedule')


def _execute_strategy_job(job):
    job_id, kind, strategy_id, token = job
    try:
        result = _strategy_service(kind).run_strategy(strategy_id, (job_id, token))
        if not result.get('success'):
            _fail_strategy_job(job, result.get('message', '策略执行失败'))
        return result
    except Exception as exc:
        logger.exception('周期策略 Job 执行异常: job_id=%s', job_id)
        _fail_strategy_job(job, f'工作进程执行异常：{type(exc).__name__}')


async def run_strategy_jobs(stopping):
    from models.scheduler.strategy_queue import claim_next, heartbeat_owned, running_jobs

    owner_id = JOB_OWNER_ID
    for job in await run_sync_complete(running_jobs, owner_id):
        await run_sync_complete(_fail_strategy_job, job, '工作进程重启，运行已中断；请手动重试', True)
    async with _job_executor(max_workers=2, thread_name_prefix='jxai-strategy-job') as executor:
        active = set()
        next_lease_check = 0
        while not stopping.is_set():
            if time.monotonic() >= next_lease_check:
                await run_sync_complete(heartbeat_owned, owner_id)
                for job in await run_sync_complete(running_jobs, owner_id):
                    await run_sync_complete(_fail_strategy_job, job,
                                            '工作进程租约到期，运行已中断；请手动重试', True)
                next_lease_check = time.monotonic() + 5
            for future in tuple(active):
                if future.done():
                    active.remove(future)
                    future.result()
            while len(active) < 2:
                try:
                    job = await run_sync_complete(claim_next, owner_id)
                except Exception:
                    logger.exception('领取周期策略任务失败')
                    break
                if job is None:
                    break
                active.add(executor.submit(_execute_strategy_job, job))
            try:
                await asyncio.wait_for(stopping.wait(), timeout=1)
            except asyncio.TimeoutError:
                pass


async def run_imports(stopping):
    from client.chromadb_client import open_existing_chroma_db
    from models.rag.vector_sources import cleanup_one_source
    from models.files.storage import FileStorageService
    from models.vector.import_queue import claim_next, fail_stale, prune_expired
    from models.vector.import_runtime import (_IMPORT_PROCESSES, _IMPORT_PROCESSES_LOCK,
                                     _import_task_timeout, _mark_import_task_failed,
                                     _start_import_process)

    def check_imports():
        fail_stale(_import_task_timeout(), _mark_import_task_failed)
        with _IMPORT_PROCESSES_LOCK:
            return any(process.is_alive() for process in _IMPORT_PROCESSES.values())

    owner_id = f'background-{os.getpid()}'
    next_cleanup = 0
    while not stopping.is_set():
        try:
            if time.monotonic() >= next_cleanup:
                await run_sync_complete(prune_expired)
                next_cleanup = time.monotonic() + 3600
            await run_sync_complete(cleanup_one_source, open_existing_chroma_db)
            active = await run_sync_complete(check_imports)
            if not active:
                claimed = await run_sync_complete(claim_next, owner_id)
                if claimed:
                    task_id, task, chunk_size, chunk_overlap = claimed
                    try:
                        file_data = await run_sync_complete(lambda: FileStorageService().read_bytes(task['file_id']))
                        if file_data is None:
                            raise FileNotFoundError('导入源文件不存在')
                        await run_sync_complete(_start_import_process, task_id, task['filename'],
                                                file_data, task['collection_name'], chunk_size, chunk_overlap)
                    except Exception as exc:
                        logger.exception('启动向量导入失败: task_id=%s', task_id)
                        await run_sync_complete(_mark_import_task_failed, task_id, f'{type(exc).__name__}: {exc}')
        except Exception:
            logger.exception('后台向量导入轮询失败')
        try:
            await asyncio.wait_for(stopping.wait(), timeout=1)
        except asyncio.TimeoutError:
            pass


async def run_workflows(stopping):
    service = await run_sync_complete(WorkflowService)
    limit = max(1, int(config.WORKFLOW_MAX_CONCURRENCY))
    async with _job_executor(max_workers=limit, thread_name_prefix='jxai-workflow-job') as executor:
        active = set()
        while not stopping.is_set():
            for future in tuple(active):
                if future.done():
                    active.remove(future)
                    future.result()
            while len(active) < limit:
                try:
                    row = await run_sync_complete(service.claim_async_run)
                except Exception:
                    import logging
                    logging.getLogger(__name__).exception('领取后台工作流失败')
                    break
                if row is None:
                    break
                active.add(executor.submit(service.execute_async_run, row))
            try:
                await asyncio.wait_for(stopping.wait(), timeout=1)
            except asyncio.TimeoutError:
                pass


async def main():
    from models.database_init import require_installed_database

    await run_sync_complete(require_installed_database)
    await run_sync_complete(preload_clients)
    stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(signum, stopping.set)
    async with app_lifespan(None):
        await asyncio.gather(run_workflows(stopping), run_imports(stopping),
                             run_scheduler_jobs(stopping),
                             run_strategy_jobs(stopping), run_scenario_jobs(stopping))


if __name__ == '__main__':
    asyncio.run(main())

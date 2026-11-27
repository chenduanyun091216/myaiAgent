"""Run one fit per job process while the consumer independently renews its lease."""
import asyncio
import logging
import time
from contextlib import asynccontextmanager

from agent.agent_studio.scenario_service import ScenarioService
from utils.async_boundary import run_sync_complete

logger = logging.getLogger(__name__)


async def run_scenario_jobs(stopping):
    service = ScenarioService()
    next_cleanup = 0
    initialized = False
    while not stopping.is_set():
        try:
            if not initialized:
                await run_sync_complete(service.initialize)
                initialized = True
            if time.monotonic() >= next_cleanup:
                next_cleanup = time.monotonic() + 3600
                await run_sync_complete(service.cleanup)
            job = await run_sync_complete(service.claim)
            if job:
                await _run_job(service, job)
                continue
        except Exception as exc:
            logger.warning("场景训练后台步骤失败 kind=%s", type(exc).__name__)
        try:
            await asyncio.wait_for(stopping.wait(), timeout=1)
        except TimeoutError:
            pass


async def _run_job(service, job):
    started = time.monotonic()
    task = asyncio.create_task(run_sync_complete(service.fit, job))
    while not task.done():
        await asyncio.wait((task,), timeout=10)
        if not task.done():
            try:
                await run_sync_complete(service.renew, job)
            except Exception as exc:
                logger.warning("场景训练续约失败 model_id=%s kind=%s", job[1], type(exc).__name__)
    try:
        result = task.result()
    except ValueError as exc:
        await run_sync_complete(service.finish, job, error=str(exc)[:500])
    except Exception as exc:
        logger.warning("场景训练失败 model_id=%s kind=%s", job[1], type(exc).__name__)
        await run_sync_complete(service.finish, job, error="训练执行失败，请检查数据与运行环境后重试")
    else:
        if result:
            await run_sync_complete(service.finish, job, result)
    logger.info("场景训练处理结束 model_id=%s duration_ms=%d", job[1], (time.monotonic() - started) * 1000)


@asynccontextmanager
async def scenario_job_lifespan():
    stopping = asyncio.Event()
    task = asyncio.create_task(run_scenario_jobs(stopping))
    try:
        yield
    finally:
        stopping.set()
        await task

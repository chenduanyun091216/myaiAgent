"""管理台「定时调度」模块的 HTTP 接口。"""

import logging
import os

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse
from utils.async_boundary import call_service

from client.async_resources import current_resources
from client.orm_client import ORMClient
from models.storage.async_operation import run_orm_operation
from models.storage.database import get_async_database
from models.scheduler.service import SchedulerError, SchedulerService
from models.scheduler.strategy_overview import STRATEGY_SOURCES, list_strategy_runs, strategy_overview
from views.workflow_view import workflow_metadata
from utils.manager_auth import approved_manager_user, aapproved_manager_user, manager_user_has_permission


logger = logging.getLogger(__name__)
scheduler_manager_router = APIRouter(prefix="/myai/apijson/manager/scheduler")


def _service():
    return SchedulerService()


def _json_error(message, status_code=400):
    return JSONResponse({"success": False, "error": message}, status_code=status_code)


def _current_user(request):
    return approved_manager_user(request)


def _can_manage(user, task):
    return bool(user and task and (user.get("is_admin") or task.get("created_by") == user.get("username")))


async def _scheduler_user(request):
    if current_resources() is not None:
        return await aapproved_manager_user(request)
    return await call_service(_current_user, request)


async def _scheduler_metadata(method, *args, **kwargs):
    if current_resources() is None:
        return await call_service(lambda: getattr(_service(), method)(*args, **kwargs))
    # Only audited repository operations reach this adapter. Runtime clients
    # are deliberately absent: scheduler execution stays in its own worker.
    return await run_orm_operation(get_async_database(), lambda storage: getattr(
        SchedulerService(mysql_client=object(), orm_client=ORMClient(storage)),
        method,
    )(*args, **kwargs))


async def _strategy_metadata(operation, *args):
    if current_resources() is None:
        return await call_service(lambda: operation(ORMClient(), *args))
    return await run_orm_operation(
        get_async_database(), lambda storage: operation(ORMClient(storage), *args),
    )


def _can_view_strategy(user, task_type):
    tab, _ = STRATEGY_SOURCES[task_type]
    return manager_user_has_permission(user, 'data:scheduler') and manager_user_has_permission(
        user, f'data:{tab}',
    )


def _run_page(payload):
    limit = int(payload.get("limit", 20) or 20)
    offset = int(payload.get("offset", 0) or 0)
    return max(1, min(limit, 100)), max(0, offset)


async def _task_or_error(request, task_id, require_owner=True):
    user = await _scheduler_user(request)
    if not user:
        return None, None, _json_error("未登录", 401)
    task = await _scheduler_metadata("get_task", task_id)
    if not task:
        return None, user, _json_error("任务不存在", 404)
    if require_owner and not _can_manage(user, task):
        return None, user, _json_error("无权操作其他用户创建的任务", 403)
    return task, user, None


def _task_payload(body):
    return {
        "task_name": body.get("task_name"),
        "task_type": body.get("task_type"),
        "config_data": body.get("config"),
        "schedule_type": body.get("schedule_type"),
        "schedule": body.get("schedule"),
        "timeout_seconds": body.get("timeout_seconds", 300),
        "retry_times": body.get("retry_times", 0),
        "retry_interval_seconds": body.get("retry_interval_seconds", 10),
        "enabled": body.get("enabled", True),
    }


async def _authorize_sql_config(task_type, config, actor, owner):
    if task_type != 'sql':
        return
    from models.scheduler.business_sql import authorize_scheduled_sql

    await call_service(authorize_scheduled_sql, config, owner, actor=actor)


@scheduler_manager_router.post("/tasks/query")
async def scheduler_tasks(request: Request, payload: dict = Body(default={})):
    user = await _scheduler_user(request)
    if not user:
        return _json_error("未登录", 401)
    try:
        tasks = await _scheduler_metadata("list_tasks")
        if payload.get("include_strategies") is True:
            summary = await _scheduler_metadata("summary", by_task=True)
            by_task = summary.pop("by_task")
            for task in tasks:
                task.update(by_task.get(task["id"], {}))
            allowed_types = [task_type for task_type in STRATEGY_SOURCES if _can_view_strategy(user, task_type)]
            if allowed_types:
                strategies, strategy_summary = await _strategy_metadata(strategy_overview, allowed_types)
                tasks = sorted([*tasks, *strategies], key=lambda task: (
                    not task["enabled"], str(task.get("next_run_at") or "9999").replace("T", " "),
                    -task["id"], task.get("task_type", ""),
                ))
                summary = {**summary, **{key: summary[key] + count for key, count in strategy_summary.items()}}
        else:
            summary = await _scheduler_metadata("summary")
        return {"success": True, "tasks": tasks, "summary": summary}
    except RuntimeError as exc:
        logger.exception("读取定时任务失败")
        return _json_error(str(exc), 503)
    except Exception:
        logger.exception("读取定时任务失败")
        return _json_error("读取定时任务失败", 500)


@scheduler_manager_router.post("/strategies/{task_type}/{strategy_id}/runs")
async def scheduler_strategy_runs(request: Request, task_type: str, strategy_id: int, payload: dict = Body(default={})):
    user = await _scheduler_user(request)
    if not user:
        return _json_error("未登录", 401)
    if task_type not in STRATEGY_SOURCES:
        return _json_error("策略类型不存在", 404)
    if not _can_view_strategy(user, task_type):
        return _json_error("无权查看该数据策略的运行记录", 403)
    try:
        page_size, offset = _run_page(payload)
    except (TypeError, ValueError, OverflowError):
        return _json_error("limit 和 offset 必须是整数", 422)
    try:
        runs = await _strategy_metadata(list_strategy_runs, task_type, strategy_id, page_size, offset)
        if runs is None:
            return _json_error("策略不存在", 404)
        return {"success": True, "runs": runs[:page_size], "has_more": len(runs) > page_size}
    except Exception:
        logger.exception("读取数据策略运行记录失败: type=%s id=%s", task_type, strategy_id)
        return _json_error("读取数据策略运行记录失败", 500)


@scheduler_manager_router.post("/options")
async def scheduler_options(request: Request, payload: dict = Body(default={})):
    user = await _scheduler_user(request)
    if not user:
        return _json_error("未登录", 401)
    try:
        workflows = await workflow_metadata("list_workflows", is_admin=True)
    except Exception:
        logger.exception("读取工作流列表失败")
        workflows = []
    return {
        "success": True,
        "workflows": [
            {"id": item.get("id"), "name": item.get("name"), "description": item.get("description", "")}
            for item in workflows
        ],
    }


@scheduler_manager_router.post("/preview")
async def scheduler_preview(request: Request):
    if not await _scheduler_user(request):
        return _json_error("未登录", 401)
    try:
        body = await request.json()
        times = await _scheduler_metadata("preview_schedule", body.get("schedule_type"), body.get("schedule") or {}, 3)
        return {"success": True, "next_run_times": times}
    except SchedulerError as exc:
        return _json_error(str(exc))
    except RuntimeError as exc:
        return _json_error(str(exc), 503)
    except ValueError:
        return _json_error("请求格式错误")
    except Exception:
        logger.exception("计算定时任务预览失败")
        return _json_error("计算定时任务预览失败", 500)


@scheduler_manager_router.post("/tasks")
async def scheduler_task_create(request: Request):
    user = await _scheduler_user(request)
    if not user:
        return _json_error("未登录", 401)
    try:
        body = await request.json()
        payload = _task_payload(body)
        await _authorize_sql_config(payload['task_type'], payload['config_data'], user, user['username'])
        task = await _scheduler_metadata("create_task", user.get("username"), **payload)
        return {"success": True, "task": task}
    except SchedulerError as exc:
        return _json_error(str(exc))
    except RuntimeError as exc:
        return _json_error(str(exc), 503)
    except ValueError:
        return _json_error("请求格式错误")
    except Exception:
        logger.exception("新增定时任务失败")
        return _json_error("新增定时任务失败", 500)


@scheduler_manager_router.post("/tasks/{task_id}")
async def scheduler_task_detail(request: Request, task_id: int, payload: dict = Body(default={})):
    task, _, error = await _task_or_error(request, task_id, require_owner=False)
    if error:
        return error
    return {"success": True, "task": task}


@scheduler_manager_router.put("/tasks/{task_id}")
async def scheduler_task_update(request: Request, task_id: int):
    task, user, error = await _task_or_error(request, task_id)
    if error:
        return error
    try:
        body = await request.json()
    except ValueError:
        return _json_error("请求格式错误")
    try:
        payload = _task_payload(body)
        await _authorize_sql_config(payload['task_type'], payload['config_data'], user, task['created_by'])
        updated = await _scheduler_metadata("update_task", task_id, **payload)
        if not updated:
            return _json_error("任务不存在", 404)
        return {"success": True, "task": updated}
    except SchedulerError as exc:
        return _json_error(str(exc))
    except RuntimeError as exc:
        return _json_error(str(exc), 503)
    except Exception:
        logger.exception("更新定时任务失败: task_id=%s", task_id)
        return _json_error("更新定时任务失败", 500)


@scheduler_manager_router.delete("/tasks/{task_id}")
async def scheduler_task_delete(request: Request, task_id: int):
    _, _, error = await _task_or_error(request, task_id)
    if error:
        return error
    try:
        if not await _scheduler_metadata("delete_task", task_id):
            return _json_error("任务不存在", 404)
        return {"success": True}
    except Exception:
        logger.exception("删除定时任务失败: task_id=%s", task_id)
        return _json_error("删除定时任务失败", 500)


@scheduler_manager_router.post("/tasks/{task_id}/enabled")
async def scheduler_task_enabled(request: Request, task_id: int):
    task, user, error = await _task_or_error(request, task_id)
    if error:
        return error
    try:
        body = await request.json()
    except ValueError:
        return _json_error("请求格式错误")
    try:
        enabled = bool(body.get("enabled", True))
        if enabled:
            await _authorize_sql_config(task['task_type'], task['config'], user, task['created_by'])
        updated = await _scheduler_metadata("set_task_enabled", task_id, enabled)
        if not updated:
            return _json_error("任务不存在", 404)
        return {"success": True, "task": updated}
    except SchedulerError as exc:
        return _json_error(str(exc))
    except RuntimeError as exc:
        return _json_error(str(exc), 503)
    except Exception:
        logger.exception("切换定时任务状态失败: task_id=%s", task_id)
        return _json_error("切换定时任务状态失败", 500)


@scheduler_manager_router.post("/tasks/{task_id}/run")
async def scheduler_task_run(request: Request, task_id: int):
    task, user, error = await _task_or_error(request, task_id)
    if error:
        return error
    try:
        await _authorize_sql_config(task['task_type'], task['config'], user, task['created_by'])
        if os.getenv('MYAI_PROCESS_ROLE') in {'web', 'scheduler'}:
            run_id = await _scheduler_metadata("run_task_now", task_id, user.get("username"))
        else:
            run_id = await call_service(lambda: _service().run_task_now(task_id, user.get("username")))
        return JSONResponse({"success": True, "run_id": run_id}, status_code=202)
    except SchedulerError as exc:
        return _json_error(str(exc), 409)
    except RuntimeError as exc:
        return _json_error(str(exc), 503)
    except Exception:
        logger.exception("立即执行定时任务失败: task_id=%s", task_id)
        return _json_error("立即执行定时任务失败", 500)


@scheduler_manager_router.post("/tasks/{task_id}/runs")
async def scheduler_task_runs(request: Request, task_id: int, payload: dict = Body(default={})):
    # 运行记录列表是只读：任务列表本身已对当前用户可见，查看其历史不应要求 owner。
    # 单条运行详情（含 SQL 输出 rows）仍由 /runs/{run_id} 的 owner 校验拦截。
    task, _, error = await _task_or_error(request, task_id, require_owner=False)
    if error:
        return error
    try:
        page_size, offset = _run_page(payload)
    except (TypeError, ValueError, OverflowError):
        return _json_error("limit 和 offset 必须是整数", 422)
    try:
        # 多取一条用来判断还有没有下一页，返回前裁掉。
        runs = await _scheduler_metadata("list_runs", task_id, page_size + 1, offset)
        has_more = len(runs) > page_size
        total = await _scheduler_metadata("count_runs", task_id)
        return {"success": True, "runs": runs[:page_size], "has_more": has_more,
                "pageSize": page_size, "pageNum": offset // page_size + 1, "total": total}
    except RuntimeError as exc:
        return _json_error(str(exc), 503)
    except Exception:
        logger.exception("读取调度运行记录失败: task_id=%s", task_id)
        return _json_error("读取调度运行记录失败", 500)


@scheduler_manager_router.post("/runs/{run_id}")
async def scheduler_run_detail(request: Request, run_id: int, payload: dict = Body(default={})):
    user = await _scheduler_user(request)
    if not user:
        return _json_error("未登录", 401)
    run = await _scheduler_metadata("get_run", run_id)
    if not run:
        return _json_error("运行记录不存在", 404)
    task = await _scheduler_metadata("get_task", run.get("task_id"))
    if not _can_manage(user, task):
        return _json_error("无权查看其他用户任务的运行记录", 403)
    return {"success": True, "run": run}

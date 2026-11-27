import logging
from contextvars import ContextVar

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse

from models.database_workbench.async_service import AsyncDatabaseWorkbenchService
from utils.async_boundary import call_service
from models.database_workbench.ai_sql import AiSqlError
from models.database_workbench.async_ai_sql import generate_business_sql
from client.business_mysql import business_mysql
from models.database_workbench.service import (
    DatabaseWorkbenchError,
    DatabaseWorkbenchPartialError,
    DatabaseWorkbenchService,
    DatabaseWorkbenchWriteConfirmationRequired,
)
from utils.manager_auth import approved_manager_user, manager_user_has_permission


logger = logging.getLogger(__name__)
_binding = ContextVar('myai_workbench_binding')


async def _bind_workbench(request: Request):
    action = request.url.path.rstrip('/').split('/r/', 1)[-1]
    if action in {'11', '12', 'sources'}:
        yield
        return
    user, error = await call_service(_database_workbench_user, request)
    if error:
        raise HTTPException(error.status_code, '当前会话无权访问数据工坊')
    payload = await request.json()
    if not isinstance(payload, dict):
        raise HTTPException(400, '请求体必须是 JSON 对象')
    purpose = 'workbench-write' if action in {'04', '05', '06', '07', '10'} else 'query'
    if purpose == 'workbench-write' and not user.get('is_admin'):
        raise HTTPException(403, '只有管理员可修改业务库')
    try:
        async with business_mysql(payload.get('data_source_id'), user=user, purpose=purpose) as (client, source):
            token = _binding.set(AsyncDatabaseWorkbenchService(client, source))
            try:
                yield
            finally:
                _binding.reset(token)
    except (ValueError, PermissionError) as exc:
        raise HTTPException(403 if isinstance(exc, PermissionError) else 400, str(exc)) from None


database_workbench_router = APIRouter(prefix="/myai/apijson/manager/r", dependencies=[Depends(_bind_workbench)])


def _online_service():
    return _binding.get()


def _error(message, status_code=400, **details):
    return JSONResponse({"success": False, "error": message, **details}, status_code=status_code)


def _database_workbench_user(
    request,
    permissions=('data:query',),
    denied_message='当前角色无权访问数据工坊',
):
    user = approved_manager_user(request)
    if not user:
        return None, _error("未登录", 401)
    if not any(manager_user_has_permission(user, permission) for permission in permissions):
        return None, _error(denied_message, 403)
    return user, None


@database_workbench_router.post("/sources")
async def workbench_sources(request: Request):
    from models.manager.connections import list_user_sources

    user, error = await call_service(_database_workbench_user, request)
    if error:
        return error
    return {'items': await call_service(list_user_sources, user, 'query')}


@database_workbench_router.post("/01")
async def list_database_objects(request: Request, payload: dict = Body(default={}, description="data_source_id: 业务连接 ID；refresh=true 时仅刷新当前数据库对象列表并清除对象详情缓存")):
    user, auth_error = await call_service(_database_workbench_user, request)
    if auth_error:
        return auth_error
    try:
        result = await _online_service().list_objects('mysql')
        result['_metadata_cache'] = {'source': 'database', 'updated_at': None}
        return result
    except (ValueError, PermissionError, DatabaseWorkbenchError) as exc:
        return _error(str(exc), 403 if isinstance(exc, PermissionError) else 400)
    except Exception:
        logger.exception("读取数据库工作台对象失败")
        return _error("读取数据库对象失败", 500)


@database_workbench_router.post("/02")
async def get_database_object(request: Request, payload: dict = Body(default={}, description="database/name/object_type；refresh=true 时重读当前对象并更新 Redis")):
    user, auth_error = await call_service(_database_workbench_user, request)
    if auth_error:
        return auth_error
    try:
        return await call_service(
            _online_service().get_object,
            "mysql", payload.get("name"), payload.get("object_type"),
            payload.get("include_properties", True) is not False,
        )
    except (ValueError, PermissionError, DatabaseWorkbenchError) as exc:
        return _error(str(exc), 403 if isinstance(exc, PermissionError) else 400)
    except Exception:
        logger.exception("读取数据库对象详情失败")
        return _error("读取数据库对象详情失败", 500)


@database_workbench_router.post("/15")
async def generate_ai_sql(request: Request, payload: dict = Body(default={})):
    user, auth_error = await call_service(_database_workbench_user, request)
    if auth_error:
        return auth_error
    try:
        return await generate_business_sql(_online_service(), payload.get('question'), payload.get('context_table'))
    except AiSqlError as exc:
        return _error(str(exc))
    except (ValueError, PermissionError, DatabaseWorkbenchError) as exc:
        return _error(str(exc), 403 if isinstance(exc, PermissionError) else 400)
    except Exception:
        logger.exception("AI SQL 生成失败")
        return _error("AI SQL 生成失败，请稍后重试", 500)


@database_workbench_router.post("/16/status")
@database_workbench_router.post("/16/refresh")
async def get_ai_sql_index_status():
    objects = await _online_service().list_objects('mysql')
    count = len(objects['tables']) + len(objects['views'])
    return {'status': 'ready', 'can_generate': bool(count), 'object_count': count}


@database_workbench_router.post("/13")
async def get_database_object_ddl(request: Request, payload: dict = Body(default={}, description="database/name/object_type；按需读取普通表创建脚本")):
    user, auth_error = await call_service(_database_workbench_user, request)
    if auth_error:
        return auth_error
    try:
        return await call_service(
            _online_service().get_object_ddl,
            "mysql", payload.get("name"), payload.get("object_type"),
        )
    except (ValueError, PermissionError, DatabaseWorkbenchError) as exc:
        return _error(str(exc), 403 if isinstance(exc, PermissionError) else 400)
    except Exception:
        logger.exception("读取数据库对象创建脚本失败")
        return _error("读取数据库对象创建脚本失败", 500)


@database_workbench_router.post("/03")
async def get_query_editability(request: Request, payload: dict = Body(default={})):
    user, auth_error = await call_service(_database_workbench_user, request)
    if auth_error:
        return auth_error
    try:
        return await call_service(
            _online_service().describe_query_editability,
            "mysql", payload.get("sql"), payload.get("columns", []), bool(user.get("is_admin")),
        )
    except (ValueError, PermissionError, DatabaseWorkbenchError) as exc:
        return _error(str(exc), 403 if isinstance(exc, PermissionError) else 400)
    except Exception:
        logger.exception("判断查询结果可编辑性失败")
        return _error("判断查询结果可编辑性失败", 500)


@database_workbench_router.post("/09")
async def get_sql_completion_catalog(request: Request, payload: dict = Body(default={}, description="database/prefix/table/tables_only；按前缀返回最多 12 个表名和 12 个字段名及其注释，不读取全库字段目录")):
    user, auth_error = await call_service(_database_workbench_user,
        request,
        ('data:query',),
        '当前角色无权读取 SQL 补全目录',
    )
    if auth_error:
        return auth_error
    try:
        return await call_service(
            _online_service().completion_catalog,
            "mysql", payload.get("prefix"), payload.get("table"), payload.get("tables_only") is True,
        )
    except (ValueError, PermissionError, DatabaseWorkbenchError) as exc:
        return _error(str(exc), 403 if isinstance(exc, PermissionError) else 400)
    except Exception:
        logger.exception("读取 SQL 补全目录失败")
        return _error("读取 SQL 补全目录失败", 500)


@database_workbench_router.post("/04")
async def preview_table_schema(request: Request, payload: dict = Body(default={})):
    user, auth_error = await call_service(_database_workbench_user, request)
    if auth_error:
        return auth_error
    try:
        return await call_service(
            _online_service().preview_table_changes,
            "mysql", payload.get("table"), payload.get("proposed"),
        )
    except (ValueError, PermissionError, DatabaseWorkbenchError) as exc:
        return _error(str(exc), 403 if isinstance(exc, PermissionError) else 400)
    except Exception:
        logger.exception("生成表结构 DDL 预览失败")
        return _error("生成表结构 DDL 预览失败", 500)


@database_workbench_router.post("/05")
async def apply_table_schema(request: Request, payload: dict = Body(default={})):
    user, auth_error = await call_service(_database_workbench_user, request)
    if auth_error:
        return auth_error
    try:
        result = await call_service(
            _online_service().apply_table_changes,
            user.get("username"), bool(user.get("is_admin")), "mysql",
            payload.get("table"), payload.get("proposed"), bool(payload.get("confirm_write")),
        )
        return result
    except DatabaseWorkbenchWriteConfirmationRequired as exc:
        return _error("表结构变更需要二次确认", 409, requires_confirmation=True, statement_type=exc.statement_type, sql=exc.sql)
    except PermissionError as exc:
        return _error(str(exc), 403)
    except DatabaseWorkbenchPartialError as exc:
        return _error(str(exc), 500, partial=True, affected_statements=exc.affected_statements)
    except (ValueError, PermissionError, DatabaseWorkbenchError) as exc:
        return _error(str(exc), 403 if isinstance(exc, PermissionError) else 400)
    except Exception:
        logger.exception("应用表结构修改失败")
        return _error("应用表结构修改失败", 500)


@database_workbench_router.post("/06")
async def update_database_rows(request: Request, payload: dict = Body(default={})):
    user, auth_error = await call_service(_database_workbench_user, request)
    if auth_error:
        return auth_error
    try:
        return await call_service(
            _online_service().update_rows,
            user.get("username"), bool(user.get("is_admin")), "mysql",
            payload.get("table"), payload.get("key_columns"), payload.get("edits"), bool(payload.get("confirm_write")),
            payload.get("inserts"), payload.get("deletes"),
        )
    except DatabaseWorkbenchWriteConfirmationRequired as exc:
        return _error("数据修改需要二次确认", 409, requires_confirmation=True, statement_type=exc.statement_type, sql=exc.sql)
    except PermissionError as exc:
        return _error(str(exc), 403)
    except (ValueError, PermissionError, DatabaseWorkbenchError) as exc:
        return _error(str(exc), 403 if isinstance(exc, PermissionError) else 400)
    except Exception:
        logger.exception("保存查询结果修改失败")
        return _error("保存查询结果修改失败", 500)


@database_workbench_router.post('/07')
async def table_context_action(request: Request, payload: dict = Body(default={})):
    user, auth_error = await call_service(_database_workbench_user, request)
    if auth_error:
        return auth_error
    from common_tools.service import CommonToolsError, WriteConfirmationRequired

    try:
        result = await call_service(
            _online_service().change_table, user.get('username'), bool(user.get('is_admin')),
            'mysql', payload.get('table'), payload.get('action'), payload.get('new_name'),
            payload.get('confirm_write') is True, payload.get('object_type') or 'TABLE',
        )
        return result
    except WriteConfirmationRequired as exc:
        return _error('表操作需要二次确认', 409, requires_confirmation=True, statement_type=exc.statement_type, sql=exc.sql)
    except PermissionError as exc:
        return _error(str(exc), 403)
    except (DatabaseWorkbenchError, CommonToolsError) as exc:
        return _error(str(exc), 403 if isinstance(exc, PermissionError) else 400)
    except Exception:
        logger.exception('数据库对象操作失败')
        return _error('数据库对象操作失败', 500)


@database_workbench_router.post('/08', response_class=StreamingResponse, responses={
    200: {'description': 'CSV 文件，或行数超限时的导出确认提示', 'content': {
        'text/csv': {'schema': {'type': 'string', 'format': 'binary'}},
        'application/json': {'schema': {'type': 'object'}},
    }},
})
async def export_database_data(request: Request, payload: dict = Body(default={}, description='database 与 table/view/sql（三选一）；表和视图最多导出前 20000 行；查询 SQL 保留自带 LIMIT')):
    user, auth_error = await call_service(_database_workbench_user, request)
    if auth_error:
        return auth_error
    if not user.get('is_admin'):
        return _error('无权导出数据，仅管理员可操作', 403)
    from urllib.parse import quote
    from starlette.background import BackgroundTask
    from models.database_workbench.async_export import export_data, probe_export_data

    try:
        if (payload.get('table') or payload.get('view')) and payload.get('confirm_large_export') is not True:
            probe = await call_service(
                probe_export_data, user.get('username'), 'mysql',
                payload.get('table'), payload.get('sql'), payload.get('view'), source=_online_service(),
            )
            if probe['truncated']:
                return JSONResponse({
                    'requires_confirmation': True,
                    'max_rows': 20000,
                    'detected_rows': probe['rows'],
                }, headers={'Cache-Control': 'no-store'})
        result = await call_service(export_data, user.get('username'), 'mysql', payload.get('table'), payload.get('sql'), payload.get('view'), source=_online_service())
        output = result['file']

        def chunks():
            try:
                while chunk := output.read(64 * 1024):
                    yield chunk
            finally:
                output.close()

        return StreamingResponse(chunks(), media_type='text/csv; charset=utf-8', background=BackgroundTask(output.close), headers={
            'Content-Disposition': f"attachment; filename*=UTF-8''{quote(result['filename'])}",
            'X-Export-Rows': str(result['rows']), 'X-Export-Truncated': str(result['truncated']).lower(), 'Cache-Control': 'no-store',
        })
    except (ValueError, PermissionError, DatabaseWorkbenchError) as exc:
        return _error(str(exc), 403 if isinstance(exc, PermissionError) else 400)
    except Exception:
        logger.exception('数据库 CSV 导出失败')
        return _error('CSV 导出失败，未生成可下载文件', 500)


@database_workbench_router.post('/11')
async def get_query_workspace(request: Request, payload: dict = Body(default={}, description='database；读取当前登录账号在指定数据库下保存的查询页和 SQL')):
    user, auth_error = await call_service(_database_workbench_user, request)
    if auth_error:
        return auth_error
    from models.database_workbench.async_workspace import load_last_database, load_workspace
    try:
        database = payload.get('data_source_id') or await call_service(load_last_database, user['username'])
        if not database:
            return {'database': None, 'workspace': None}
        from models.manager.connections import list_user_sources
        sources = await call_service(list_user_sources, user, 'query')
        if not any(item['id'] == database for item in sources):
            if payload.get('data_source_id'):
                return _error('当前数据源不可用', 403)
            return {'database': None, 'workspace': None}
        return {'database': database, 'workspace': await call_service(load_workspace, user['username'], database)}
    except ValueError as exc:
        return _error(str(exc), 403 if isinstance(exc, PermissionError) else 400)
    except Exception:
        logger.exception('读取查询草稿失败')
        return _error('读取查询草稿失败，请重试', 500)


@database_workbench_router.post('/12')
async def save_query_workspace(request: Request, payload: dict = Body(default={}, description='database、queries[{id,name,sql}]、activeId；只保存当前登录账号在该数据库下的草稿，不执行 SQL')):
    user, auth_error = await call_service(_database_workbench_user, request)
    if auth_error:
        return auth_error
    from models.database_workbench.async_workspace import save_workspace
    from models.manager.connections import list_user_sources
    sources = await call_service(list_user_sources, user, 'query')
    if not any(item['id'] == payload.get('data_source_id') for item in sources):
        return _error('当前数据源不可用', 403)
    try:
        await call_service(save_workspace, user['username'], {**payload, 'database': payload.get('data_source_id')})
        return {'success': True}
    except ValueError as exc:
        return _error(str(exc), 403 if isinstance(exc, PermissionError) else 400)
    except Exception:
        logger.exception('保存查询草稿失败')
        return _error('保存查询草稿失败，请重试', 500)

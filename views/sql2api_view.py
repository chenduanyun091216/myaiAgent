"""Management and authenticated published SQL APIs; transport uses app middleware."""
import logging
from urllib.parse import urlsplit
from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.routing import compile_path
from models.sql2api.repository import Conflict
from models.sql2api.service import AsyncService, NotFound, Forbidden
from utils.manager_auth import aapproved_manager_user

logger = logging.getLogger(__name__)
manager_router = APIRouter(prefix='/myai/apijson/manager/sql2api', tags=['SQL2API'])
public_router = APIRouter(tags=['SQL2API published'])


def service():
    return AsyncService()


def error(exc):
    if isinstance(exc, (NotFound, Forbidden, Conflict, ValueError, PermissionError)):
        status = 404 if isinstance(exc, NotFound) else 403 if isinstance(exc, (Forbidden, PermissionError)) else 409 if isinstance(exc, Conflict) else 400
        return JSONResponse({'error': str(exc)}, status_code=status)
    logger.error('sql2api operation failed: %s', type(exc).__name__)
    return JSONResponse({'error': 'sql2api 操作失败，请检查数据库连接或 SQL；详情请联系管理员'}, status_code=503)


def route_contracts(routes, prefix=''):
    # FastAPI may retain nested include contexts rather than flatten APIRoutes.
    for route in routes:
        path = getattr(route, 'path', None)
        if path is not None:
            yield prefix + path, getattr(route, 'methods', set()) or set()
        elif getattr(route, 'original_router', None) is not None:
            include_prefix = getattr(route.include_context, 'prefix', '')
            yield from route_contracts(route.original_router.routes, prefix + include_prefix)


def reserved_prefixes(request):
    prefix = '/myai/apijson/'
    return {path[len(prefix):].split('/')[0].lower() for path, _ in route_contracts(request.app.routes)
            if path.startswith(prefix) and '{' not in path[len(prefix):].split('/')[0]} - {'sql2api'} | {'agent', 'scene', 'data-distribution'}


@manager_router.post('/catalog')
async def catalog(request: Request, payload: dict = Body(default={})):
    user = await aapproved_manager_user(request)
    if not user:
        return JSONResponse({'error': '未登录'}, status_code=401)
    try:
        from models.manager.connections import list_user_sources
        from utils.async_boundary import call_service

        result = await service().list(user)
        result["sources"] = await call_service(list_user_sources, user, "sql2api")
        return result
    except Exception as exc:
        return error(exc)


@manager_router.post('/change')
async def change(request: Request, payload: dict = Body(...)):
    user = await aapproved_manager_user(request)
    if not user:
        return JSONResponse({'error': '未登录'}, status_code=401)
    try:
        reserved = reserved_prefixes(request)
        if payload.get('action') == 'create-folder':
            from models.manager.config import get_app_config
            for item in (await run_in_threadpool(get_app_config)).get('proxy_routes', []):
                path = urlsplit(item.get('request_route', '')).path
                if path.startswith('/myai/apijson/'):
                    reserved.add(path[len('/myai/apijson/'):].split('/')[0].lower())
        result = await service().change(user, payload, reserved)
        if 'issued_credential' in result:
            return JSONResponse(result, headers={'Cache-Control': 'no-store'})
        return result
    except Exception as exc:
        return error(exc)


@manager_router.post('/trial')
async def trial(request: Request, payload: dict = Body(...)):
    user = await aapproved_manager_user(request)
    if not user:
        return JSONResponse({'error': '未登录'}, status_code=401)
    try:
        return await service().trial(user, payload)
    except Exception as exc:
        return error(exc)


async def _invoke(request: Request, prefix: str, path: str):
    # Registered last. Existing app auth/encryption applies before dispatch.
    try:
        if prefix in reserved_prefixes(request):
            allowed = set()
            for route_path, methods in route_contracts(request.app.routes):
                if '{prefix}' not in route_path and compile_path(route_path)[0].fullmatch(request.url.path):
                    allowed.update(methods)
            if allowed:
                return JSONResponse({'detail': 'Method Not Allowed'}, status_code=405, headers={'Allow': ', '.join(sorted(allowed))})
            raise NotFound('接口不存在')
        if request.method == 'GET':
            if any(len(request.query_params.getlist(name)) != 1 for name in request.query_params):
                raise ValueError('不支持重复的查询参数')
            values = dict(request.query_params)
        else:
            if request.headers.get('content-type', '').split(';')[0].strip().lower() != 'application/json':
                return JSONResponse({'error': '请求必须使用加密的 JSON Content-Type'}, status_code=415)
            values = await request.json()
        if not isinstance(values, dict):
            raise ValueError('参数必须是 JSON 对象')
        scheme, _, token = request.headers.get('Authorization', '').partition(' ')
        if scheme.lower() != 'bearer' or len(token) > 128:
            token = ''
        return await service().invoke(prefix, path, request.method, values, token=token)
    except Exception as exc:
        return error(exc)


@public_router.api_route('/myai/apijson/sql2api/{prefix}/{path:path}', methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'], include_in_schema=False)
async def invoke(request: Request, prefix: str, path: str):
    return await _invoke(request, prefix, path)


@manager_router.post('/completion')
async def completion(request: Request, payload: dict = Body(default={})):
    from client.business_mysql import business_mysql

    user = await aapproved_manager_user(request)
    try:
        async with business_mysql(payload.get('data_source_id'), user=user, purpose='sql2api') as (client, source):
            prefix = str(payload.get('prefix') or '')[:64].casefold()
            table = payload.get('table')
            allowed = source.settings['tables']
            tables = [{'name': name, 'type': '表'} for name in allowed if name.casefold().startswith(prefix)][:12]
            columns = []
            if table in allowed and not payload.get('tables_only'):
                rows = await client.execute_query(
                    'SELECT COLUMN_NAME AS name, COLUMN_TYPE AS type, COLUMN_COMMENT AS description '
                    'FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s '
                    'ORDER BY ORDINAL_POSITION',
                    (source.settings['schema'], table),
                )
                columns = [row for row in rows if row['name'].casefold().startswith(prefix)][:12]
        return {'tables': tables, 'columns': columns}
    except Exception as exc:
        return error(exc)

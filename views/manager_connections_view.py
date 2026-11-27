"""Admin-only API for connection settings and synthetic connection checks."""

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse

from models.manager.connection_probe import test_connection
from models.manager.connections import (ConnectionConflict, ConnectionReferenced, delete_connection, inspect_references,
                                       list_connections, save_connection,
                                       set_model_default, clear_model_default)
from utils.async_boundary import call_service
from utils.manager_auth import aapproved_manager_user

router = APIRouter(prefix='/connections')


@router.post('/{kind}')
async def connection_action(request: Request, kind: str, payload: dict = Body(default={})):
    user = await aapproved_manager_user(request)
    if not user or not user.get('is_admin'):
        return JSONResponse({'error': '只有管理员可以维护连接配置'}, status_code=403)
    if kind not in ('model', 'data-source'):
        return JSONResponse({'error': '连接类型不存在'}, status_code=404)
    action = payload.get('action', 'list')
    try:
        if action == 'save':
            await call_service(save_connection, kind, payload)
        elif action == 'test':
            probe = await call_service(test_connection, kind, payload.get('id'), payload.get('version'), payload.get('capability'))
        elif action == 'set-default' and kind == 'model':
            await call_service(set_model_default, payload.get('role'), payload.get('id'), payload.get('version'))
        elif action == 'clear-default' and kind == 'model':
            await call_service(clear_model_default, payload.get('role'), payload.get('id'))
        elif action == 'delete':
            await call_service(delete_connection, kind, payload.get('id'), payload.get('version'))
        elif action == 'references':
            return {'items': await call_service(inspect_references, kind, payload.get('id'))}
        elif action != 'list':
            raise ValueError('操作不受支持')
        result = await call_service(list_connections, kind)
        if action == 'test':
            result['test_result'] = probe
        return result
    except ConnectionReferenced as exc:
        return JSONResponse({'error': str(exc), 'references': exc.references}, status_code=409)
    except ConnectionConflict as exc:
        return JSONResponse({'error': str(exc)}, status_code=409)
    except ValueError as exc:
        return JSONResponse({'error': str(exc)}, status_code=400)
    except RuntimeError as exc:
        return JSONResponse({'error': str(exc)}, status_code=503)


@router.post('/data-source/options')
async def data_source_options(request: Request, payload: dict = Body(default={})):
    from models.manager.connections import list_user_sources
    from utils.manager_auth import manager_user_has_permission

    purpose = payload.get('purpose')
    permissions = {
        'query': 'data:query', 'workbench-write': 'data:query', 'scheduler': 'data:scheduler', 'scheduler-write': 'data:scheduler',
        'integration-read': 'data:integration', 'integration-write': 'data:integration', 'import': 'data:import',
        'nl2sql': 'chat', 'agent': 'chat', 'workflow-read': 'workflow', 'workflow-write': 'workflow', 'vector': 'vector',
    }
    user = await aapproved_manager_user(request)
    allowed = isinstance(purpose, str) and purpose in permissions and (
        manager_user_has_permission(user, permissions[purpose])
        or purpose == 'agent' and manager_user_has_permission(user, 'agent-studio')
    )
    if not allowed:
        return JSONResponse({'error': '当前角色无权选择此用途的数据源'}, status_code=403)
    return {'items': await call_service(list_user_sources, user, purpose)}



@router.post('/model/options')
async def model_options(request: Request, payload: dict = Body(default={})):
    from models.manager.connections import list_user_models
    from utils.manager_auth import manager_user_has_permission

    user = await aapproved_manager_user(request)
    if not any(manager_user_has_permission(user, capability) for capability in ('chat', 'agent-studio', 'workflow')):
        return JSONResponse({'error': '当前角色无权选择模型'}, status_code=403)
    try:
        return {'items': await call_service(list_user_models, payload.get('role', 'chat'))}
    except (TypeError, ValueError) as exc:
        return JSONResponse({'error': '无效的模型用途'}, status_code=400)

"""Authenticated APIs for account-scoped Manager quick access."""

import logging

from fastapi import APIRouter, Body, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from models.manager.quick_access import QuickAccessError, QuickAccessService
from utils.manager_auth import approved_manager_user


logger = logging.getLogger(__name__)
quick_access_router = APIRouter(prefix='/myai/apijson/manager/quick-access', tags=['管理台快捷收藏'])


def _response(data, status=200):
    return JSONResponse(jsonable_encoder(data), status_code=status, headers={'Cache-Control': 'no-store'})


@quick_access_router.post('/query')
def load_quick_access(request: Request, _payload: dict = Body(default={})):
    user = approved_manager_user(request)
    if not user:
        return _response({'error': '未登录'}, 401)
    try:
        return _response({'success': True, 'items': QuickAccessService().load(user['username'], bool(user.get('is_admin')))})
    except Exception:
        logger.exception('读取快捷收藏失败')
        return _response({'success': False, 'error': '快捷收藏暂时无法读取，请稍后重试'}, 500)


@quick_access_router.post('')
def save_quick_access(request: Request, payload: dict = Body(default={})):
    user = approved_manager_user(request)
    if not user:
        return _response({'error': '未登录'}, 401)
    try:
        items = QuickAccessService().save(user['username'], payload.get('items'), bool(user.get('is_admin')))
        return _response({'success': True, 'items': items})
    except QuickAccessError as exc:
        return _response({'success': False, 'error': str(exc)}, 422)
    except Exception:
        logger.exception('保存快捷收藏失败')
        return _response({'success': False, 'error': '快捷收藏暂时无法保存，请稍后重试'}, 500)

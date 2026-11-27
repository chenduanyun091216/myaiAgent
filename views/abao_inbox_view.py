"""Authenticated Manager inbox endpoints."""
from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse

from models.storage.async_operation import run_orm_operation
from models.storage.database import get_async_database
from models.wichat.announcements import announcement_history, manage_announcement, publish_announcement
from models.wichat.async_service import _CommittedClient
from models.wichat.inbox import query_inbox, read_inbox
from models.wichat.service import WiChatService
from utils.manager_auth import aapproved_manager_user, manager_user_has_permission

router = APIRouter(prefix='/myai/apijson/manager/abao-inbox')


def _fail(message, status=400):
    return JSONResponse({'success': False, 'error': message}, status_code=status)


async def _run(operation, *args):
    return await run_orm_operation(
        get_async_database(), lambda storage: operation(WiChatService(_CommittedClient(storage)), *args),
    )


@router.post('/query')
async def query(request: Request, payload: dict = Body(default={})):
    user = await aapproved_manager_user(request)
    if not user or payload.get('expected_user', user['username']) != user['username']:
        return _fail('登录会话已变化', 401)
    offset, limit = payload.get('offset', 0), payload.get('limit', 20)
    if type(offset) is not int or not 0 <= offset <= 10000 or type(limit) is not int or not 1 <= limit <= 50:
        return _fail('分页参数无效')
    return {'success': True, **await _run(query_inbox, user['username'], offset, limit)}


@router.post('/read')
async def read(request: Request, payload: dict = Body(default={})):
    user = await aapproved_manager_user(request)
    if not user or payload.get('expected_user', user['username']) != user['username']:
        return _fail('登录会话已变化', 401)
    announcements = payload.get('announcement_ids', [])
    conversations = payload.get('conversations', [])
    if not isinstance(announcements, list) or len(announcements) > 50 or any(
        not isinstance(value, str) or not 1 <= len(value) <= 32 for value in announcements
    ):
        return _fail('公告 ID 无效')
    if not isinstance(conversations, list) or len(conversations) > 50 or any(
        not isinstance(item, dict) or set(item) - {'conversation_id', 'through_message_id', 'category'}
        or not isinstance(item.get('conversation_id'), str) or not 1 <= len(item['conversation_id']) <= 32
        or type(item.get('through_message_id')) is not int or not 0 < item['through_message_id'] < 2**63
        or item.get('category') not in (None, 'chat', 'alert')
        for item in conversations
    ):
        return _fail('会话已读位置无效')
    return {'success': True, **await _run(read_inbox, user['username'], list(dict.fromkeys(announcements)), conversations)}


@router.post('/announcements/history')
async def history(request: Request, payload: dict = Body(default={})):
    user = await aapproved_manager_user(request)
    if not user or payload.get('expected_user', user['username']) != user['username']:
        return _fail('登录会话已变化', 401)
    if getattr(getattr(request, 'state', None), 'workflow_internal', False) or not manager_user_has_permission(user, 'system:announcements'):
        return _fail('无权管理公告', 403)
    offset = payload.get('offset', 0)
    if type(offset) is not int or not 0 <= offset <= 1000000:
        return _fail('分页参数无效')
    return {'success': True, **await _run(announcement_history, offset, 20)}


@router.post('/announcements/publish')
async def publish(request: Request, payload: dict = Body(default={})):
    user = await aapproved_manager_user(request)
    if not user or payload.get('expected_user', user['username']) != user['username']:
        return _fail('登录会话已变化', 401)
    if getattr(getattr(request, 'state', None), 'workflow_internal', False) or not manager_user_has_permission(user, 'system:announcements'):
        return _fail('无权发布公告', 403)
    try:
        result = await _run(publish_announcement, user['username'], payload.get('title'),
                            payload.get('rich_body'), payload.get('role_ids'), payload.get('duration_days', 30))
    except ValueError as error:
        return _fail(str(error))
    return {'success': True, **result}


@router.post('/announcements/{announcement_id}/{action}')
async def manage(request: Request, announcement_id: str, action: str, payload: dict = Body(default={})):
    user = await aapproved_manager_user(request)
    if not user or payload.get('expected_user', user['username']) != user['username']:
        return _fail('登录会话已变化', 401)
    if getattr(getattr(request, 'state', None), 'workflow_internal', False) or not manager_user_has_permission(user, 'system:announcements'):
        return _fail('无权管理公告', 403)
    if action not in {'stop', 'resume', 'delete'} or not 1 <= len(announcement_id) <= 32:
        return _fail('公告操作无效')
    try:
        managed = await _run(manage_announcement, announcement_id, action)
    except ValueError as error:
        return _fail(str(error))
    if not managed:
        return _fail('公告不存在或不属于人工发布历史', 404)
    return {'success': True}

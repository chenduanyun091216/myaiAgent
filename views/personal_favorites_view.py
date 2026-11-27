"""Owner-scoped personal favorites and authorized file management previews."""

import logging

from fastapi import APIRouter, Body, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse
from client.async_resources import current_resources
from utils.async_boundary import call_service
from starlette.datastructures import UploadFile

from models.files.preview import file_preview_response
from models.files.storage import FAVORITE_FILE_API_PREFIX
from models.files.favorites import FavoriteError
from models.files.async_favorites import AsyncPersonalFavoritesService
from utils.manager_auth import approved_manager_user, aapproved_manager_user

logger = logging.getLogger(__name__)
personal_favorites_router = APIRouter(prefix='/myai/apijson/manager/personal-favorites', tags=['个人收藏箱'])
favorite_files_router = APIRouter(prefix=FAVORITE_FILE_API_PREFIX, tags=['文件管理'])


def _service():
    return AsyncPersonalFavoritesService()


async def _current_user(request):
    resources = current_resources()
    return await call_service(aapproved_manager_user if resources is not None else approved_manager_user, request)


def _response(data, status_code=200):
    return JSONResponse(jsonable_encoder(data), status_code=status_code, headers={'Cache-Control': 'no-store'})


def _error(exc):
    if isinstance(exc, FavoriteError):
        return _response({'success': False, 'error': str(exc)}, exc.status_code)
    logger.exception('个人收藏箱操作失败')
    return _response({'success': False, 'error': '收藏箱操作失败，请稍后重试'}, 500)


@personal_favorites_router.post('/query')
async def list_favorites(request: Request, payload: dict = Body(default={})):
    user = await _current_user(request)
    if not user:
        return _response({'error': '未登录'}, 401)
    try:
        try:
            limit = int(payload.get('limit', 40) or 40)
            offset = int(payload.get('offset', 0) or 0)
        except (TypeError, ValueError):
            return _response({'error': 'limit 和 offset 必须是整数'}, 422)
        q = str(payload.get('q') or '')
        kind = str(payload.get('kind') or '')
        limit = min(100, max(1, limit))
        offset = max(0, offset)
        return _response({'success': True, **await call_service(_service().list, user['username'], q, kind, limit, offset),
                          'pageSize': limit, 'pageNum': offset // limit + 1})
    except Exception as exc:
        return _error(exc)


@personal_favorites_router.post('')
async def create_favorite(request: Request):
    user = await _current_user(request)
    if not user:
        return _response({'error': '未登录'}, 401)
    try:
        payload = await request.json()
        item = await call_service(_service().create, user['username'], payload)
        return _response({'success': True, 'item': item}, 201)
    except ValueError:
        return _response({'error': '收藏内容格式无效'}, 400)
    except Exception as exc:
        return _error(exc)


@personal_favorites_router.post('/upload')
async def upload_favorite(request: Request):
    user = await _current_user(request)
    if not user:
        return _response({'error': '未登录'}, 401)
    if not request.headers.get('content-type', '').lower().startswith('multipart/form-data'):
        return _response({'error': '文件上传必须使用 multipart/form-data'}, 415)
    try:
        service = _service()
        async with request.form() as form:
            upload = form.get('file')
            if not isinstance(upload, UploadFile):
                raise FavoriteError('请选择文件')
            data = await upload.read(service.max_file_bytes + 1)
            payload = {'title': form.get('title', ''), 'content': form.get('content', '')}
            item = await call_service(service.upload, user['username'], payload, data, upload.filename)
        return _response({'success': True, 'item': item}, 201)
    except Exception as exc:
        return _error(exc)


@personal_favorites_router.put('/{item_id}')
async def update_favorite(request: Request, item_id: str):
    user = await _current_user(request)
    if not user:
        return _response({'error': '未登录'}, 401)
    try:
        payload = await request.json()
        item = await call_service(_service().update, user['username'], item_id, payload)
        return _response({'success': True, 'item': item})
    except ValueError:
        return _response({'error': '收藏内容格式无效'}, 400)
    except Exception as exc:
        return _error(exc)


@personal_favorites_router.put('/{item_id}/pin')
async def pin_favorite(request: Request, item_id: str):
    user = await _current_user(request)
    if not user:
        return _response({'error': '未登录'}, 401)
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise FavoriteError('收藏内容格式无效')
        item = await call_service(_service().set_pinned, user['username'], item_id, payload.get('pinned'))
        return _response({'success': True, 'item': item})
    except ValueError:
        return _response({'error': '收藏内容格式无效'}, 400)
    except Exception as exc:
        return _error(exc)


@personal_favorites_router.delete('/{item_id}')
async def delete_favorite(request: Request, item_id: str):
    user = await _current_user(request)
    if not user:
        return _response({'error': '未登录'}, 401)
    try:
        return _response({'success': True, **await call_service(_service().delete, user['username'], item_id)})
    except Exception as exc:
        return _error(exc)


async def _favorite_file_response(request, item_id, *, catalog=False, preview=False, inline=False):
    user = await _current_user(request)
    if not user:
        return _response({'error': '未登录'}, 401)
    try:
        filename, path = await call_service(
            _service().file_for_viewer, user['username'], item_id, catalog and bool(user.get('is_admin')),
        )
        if preview:
            prefix = FAVORITE_FILE_API_PREFIX if catalog else personal_favorites_router.prefix
            return await call_service(file_preview_response, request, filename, path, f'{prefix}/{item_id}/download')
        headers = {'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'}
        if inline and filename.lower().endswith('.pdf'):
            return FileResponse(path, media_type='application/pdf', content_disposition_type='inline', filename=filename, headers=headers)
        return FileResponse(path, filename=filename, media_type='application/octet-stream', headers=headers)
    except Exception as exc:
        return _error(exc)


@personal_favorites_router.get('/{item_id}/download')
async def download_favorite(request: Request, item_id: str, inline: bool = False):
    return await _favorite_file_response(request, item_id, inline=inline)


@personal_favorites_router.get('/{item_id}/preview')
async def preview_favorite(request: Request, item_id: str):
    return await _favorite_file_response(request, item_id, preview=True)


@favorite_files_router.get('/{item_id}/download')
async def download_catalog_favorite(request: Request, item_id: str, inline: bool = False):
    return await _favorite_file_response(request, item_id, catalog=True, inline=inline)


@favorite_files_router.get('/{item_id}/preview')
async def preview_catalog_favorite(request: Request, item_id: str):
    return await _favorite_file_response(request, item_id, catalog=True, preview=True)

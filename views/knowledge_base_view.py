"""Manager knowledge publication, discovery and file access."""

import logging
import uuid
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Body, Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from functools import partial
from models.rag.budget import RetrievalBudget, await_retrieval
from models.document_import.limits import reject_legacy_word
from models.knowledge_base.service import DuplicateKnowledgeWarning, KnowledgeBaseService, MAX_FILE_BYTES
from models.knowledge_base.categories import CATEGORIES
from models.manager.summary_cache import cached_summary
from models.files.preview import file_preview_response
from models.wichat.memory import AbaoMemoryService
from models.wichat.memory_judge import capture_judged_memory
from utils.manager_auth import approved_manager_user

router = APIRouter(prefix='/myai/apijson/manager/knowledge')
logger = logging.getLogger(__name__)


def _user(request):
    user = approved_manager_user(request)
    if not user:
        raise PermissionError('未登录')
    return user['username']


def _error(exc):
    if isinstance(exc, PermissionError):
        return JSONResponse({'success': False, 'error': str(exc)}, status_code=403)
    if isinstance(exc, TimeoutError):
        return JSONResponse({'success': False, 'error': '知识检索超时'}, status_code=504)
    if isinstance(exc, ValueError):
        return JSONResponse({'success': False, 'error': str(exc)}, status_code=400)
    logger.exception('知识库操作失败')
    return JSONResponse({'success': False, 'error': '知识库暂不可用'}, status_code=500)


def _duplicate_warning(duplicates):
    return {'success': False, 'duplicate_warning': True, 'duplicates': duplicates}


@router.post('/home')
def home(request: Request, payload: dict = Body(default={})):
    try:
        username = _user(request)
        service = KnowledgeBaseService()
        return {'success': True, 'categories': list(CATEGORIES), 'statistics': cached_summary('knowledge-statistics', 30, service.statistics),
                'hot': service.lists(username, 'hot', 12), 'leaders': cached_summary('knowledge-leaders', 30, service.leaderboard),
                'questions': cached_summary('knowledge-questions', 30, service.popular_queries), 'history': service.search_history(username)}
    except Exception as exc:
        return _error(exc)


@router.post('/list')
def list_items(request: Request, payload: dict = Body(default={})):
    try:
        username = _user(request)
        scope = payload.get('scope') or 'mine'
        offset = int(payload.get('offset') or 0) if payload.get('offset') is not None else 0
        requested_limit = payload.get('limit')
        limit = None if scope == 'contributor' else (int(requested_limit) if requested_limit is not None else 30)
        items, total = KnowledgeBaseService().lists(
            username, scope, limit=limit, author=payload.get('author'), offset=offset,
            with_total=True)
        return {'success': True, 'items': items, 'total': total}
    except Exception as exc:
        return _error(exc)


@router.post('/search')
async def search(request: Request, payload: dict = Body(default={}), background_tasks: BackgroundTasks = None):
    try:
        username = _user(request)
        service = KnowledgeBaseService()
        category = payload.get('category') or 'all'
        if 'offset' in payload:
            try:
                offset = int(payload['offset'])
            except (TypeError, ValueError) as exc:
                raise ValueError('offset 必须为整数') from exc
            items, more = await await_retrieval(
                RetrievalBudget(), run_in_threadpool,
                partial(service.search_page, payload.get('q'), category, username, offset),
            )
            if offset > 0:
                return {'success': True, 'items': items, 'has_more': more}
        else:
            more = None
            items = await await_retrieval(
                RetrievalBudget(), run_in_threadpool,
                partial(service.search, payload.get('q'), 20, category, username),
            )
        try:
            query = str(payload.get('q') or '').strip()
            if query:
                excerpt = '\n'.join(str(item.get('title') or '') for item in items[:5])
                source_id = uuid.uuid5(uuid.NAMESPACE_URL, f"{username}:{query}").hex
                if background_tasks is not None:
                    background_tasks.add_task(capture_judged_memory, AbaoMemoryService(), username,
                        'knowledge', source_id, query[:3000], excerpt, username)
                await run_in_threadpool(AbaoMemoryService().capture_follow_up_if_needed, username, 'knowledge',
                    source_id, query)
        except Exception:
            logger.exception('记录 A宝知识库跟进失败')
        return {'success': True, 'items': items, **({'has_more': more} if more is not None else {})}
    except Exception as exc:
        return _error(exc)


@router.post('/history/clear')
def clear_history(request: Request, payload: dict = Body(default={})):
    try:
        KnowledgeBaseService().clear_search_history(_user(request))
        return {'success': True}
    except Exception as exc:
        return _error(exc)


@router.post('/text')
def create_text(request: Request, payload: dict = Body(default={})):
    try:
        username = _user(request)
        service = KnowledgeBaseService()
        duplicates = service.find_duplicates(payload.get('content'))
        if payload.get('allow_duplicates') is not True and (duplicates['content'] or duplicates['files']):
            return _duplicate_warning(duplicates)
        item = service.create_text(username, payload.get('title'), payload.get('content'), payload.get('category'))
        return JSONResponse({'success': True, 'item': item}, status_code=201)
    except Exception as exc:
        return _error(exc)


@router.post('/file')
async def create_file(request: Request):
    try:
        username = await run_in_threadpool(_user, request)
        if not request.headers.get('content-type', '').lower().startswith('multipart/form-data'):
            raise ValueError('文件上传必须使用 multipart/form-data')
        async with request.form() as form:
            uploads = form.getlist('files') or form.getlist('file')
            if len(uploads) > 10 or any(not isinstance(upload, UploadFile) for upload in uploads):
                raise ValueError('最多上传 10 个附件')
            for upload in uploads:
                reject_legacy_word(upload.filename)
            attachments = []
            total = 0
            for upload in uploads:
                data = await upload.read(MAX_FILE_BYTES - total + 1)
                total += len(data)
                if total > MAX_FILE_BYTES:
                    raise ValueError('附件总大小不能超过 100 MiB')
                attachments.append((upload.filename or 'upload.bin', upload.content_type, data))
            service = KnowledgeBaseService()
            duplicates = await run_in_threadpool(service.find_duplicates, form.get('content'), attachments)
            allow_duplicates = str(form.get('allow_duplicates') or '').lower() in ('1', 'true')
            if not allow_duplicates and (duplicates['content'] or duplicates['files']):
                return _duplicate_warning(duplicates)
            item = await run_in_threadpool(service.create_entry, username, form.get('title'),
                form.get('content'), attachments, form.get('category'),
                str(form.get('ocr_images') or '').lower() in ('1', 'true'))
        return JSONResponse({'success': True, 'item': item}, status_code=201)
    except Exception as exc:
        return _error(exc)


@router.post('/wichat')
def publish_wichat(request: Request, payload: dict = Body(default={})):
    try:
        username = _user(request)
        raw_ids = payload.get('message_ids')
        if raw_ids is None:
            raw_ids = payload.get('message_id')
        if raw_ids is None:
            raw_ids = []
        if not isinstance(raw_ids, (list, tuple)):
            raw_ids = [raw_ids]
        items = KnowledgeBaseService().publish_messages(username,
            str(payload.get('conversation_id') or ''), raw_ids,
            allow_duplicates=payload.get('allow_duplicates') is True)
        return {'success': True, 'items': items,
                'item': items[0] if len(items) == 1 else None}
    except DuplicateKnowledgeWarning as exc:
        return _duplicate_warning(exc.duplicates)
    except Exception as exc:
        return _error(exc)


@router.post('/{item_id}/detail')
def detail(request: Request, item_id: str, payload: dict = Body(default={})):
    try:
        username = _user(request)
        return {'success': True, 'item': KnowledgeBaseService().detail(username, item_id)}
    except Exception as exc:
        return _error(exc)


@router.post('/{item_id}/like')
def like(request: Request, item_id: str, payload: dict = Body(default={})):
    try:
        username = _user(request)
        return {'success': True, 'liked': KnowledgeBaseService().like(username, item_id)}
    except Exception as exc:
        return _error(exc)


@router.post('/{item_id}/edit')
def edit(request: Request, item_id: str, payload: dict = Body(default={})):
    try:
        item = KnowledgeBaseService().edit(_user(request), item_id, payload.get('title'),
                                           payload.get('content'), payload.get('category'))
        return {'success': True, 'item': item}
    except Exception as exc:
        return _error(exc)


@router.post('/{item_id}/delete')
def delete_item(request: Request, item_id: str, payload: dict = Body(default={})):
    try:
        KnowledgeBaseService().remove(_user(request), item_id)
        return {'success': True}
    except Exception as exc:
        return _error(exc)


@router.get('/{item_id}/file')
def file(request: Request, item_id: str, inline: bool = False, file_id: str | None = None):
    try:
        _user(request)
        service = KnowledgeBaseService()
        file_id = service.file(item_id, file_id)
        metadata = service.files.get_file(file_id)
        if metadata is None:
            raise ValueError('知识文件不存在')
        if inline:
            download_url = f'/myai/apijson/manager/knowledge/{quote(item_id, safe="")}/file?file_id={quote(file_id, safe="")}'
            return file_preview_response(request, metadata['original_name'], service.files.file_path(file_id), download_url)
        media_type = metadata.get('media_type') or 'application/octet-stream'
        filename = quote(metadata.get('original_name') or 'download.bin', safe='')
        return Response(service.files.read_bytes(file_id), media_type=media_type,
            headers={'Content-Disposition': f"attachment; filename*=UTF-8''{filename}",
                     'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'})
    except Exception as exc:
        return _error(exc)

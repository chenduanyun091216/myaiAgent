import hashlib
import logging
import os
import re
import time
import uuid

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from models.manager.summary_cache import cached_summary, acached_summary
from fastapi.responses import JSONResponse
from utils.async_boundary import call_service, await_complete
from client.async_resources import current_resources
from client.chromadb_client import delete_chroma_collection, get_chroma_db, is_internal_collection, open_existing_chroma_db, resolve_collection_name
from client.redis_client import get_redis
from config import config
from models.exceptions import InvalidRequestException
from models.document_import.service import CHUNK_OVERLAP, CHUNK_SIZE
from models.document_import.limits import validate_upload
from models.manager.config import get_app_config
from models.manager.async_config import get_app_config as aget_app_config
from models.llm.reranker import rerank_documents
from models.rag.scope import (
    ABAO_COLLECTION_PREFIX, PUBLIC_COLLECTIONS, is_published_knowledge_chunk, personal_collection_name, published_knowledge_ids, resolve_owner_scope,
)
from models.storage.database import get_database
from models.vector.service import VectorService
from models.vector.source_cleanup import delete_source_index, source_import_key as _source_import_key
from models.vector import listing as document_listing
from models.vector.async_import_state import AsyncImportState
from models.vector.import_runtime import (
    _IMPORT_SLOT_KEY,
    _IMPORT_TASK_PREFIX,
    _IMPORT_TASK_TTL,
    _acquire_import_slot,
    _create_import_task,
    _get_import_task,
    _import_task_timeout,
    _mark_import_task_failed,
    _release_import_slot,
    _start_import_process,
    _update_import_task,
)
from models.manager.users import ManagerUserService
from models.manager.async_users import run_user_operation
from models.files.storage import FileStorageError, FileStorageService
from models.files.async_storage import AsyncFileStorageService
from utils.request_validator import RequestValidator
from utils.manager_auth import approved_manager_user, aapproved_manager_user
from starlette.datastructures import UploadFile

_COLLECTION_NAME_RE = re.compile(r'^[A-Za-z0-9_]+$')
_EXISTING_COLLECTION_NAME_RE = re.compile(r'^[A-Za-z0-9_.-]+$')
logger = logging.getLogger(__name__)
_DOCUMENT_SEARCH_MAX_RESULTS = 100


def _manager_user(request):
    return approved_manager_user(request)


_UNSET_USER = object()


def _collection_write_check(request, collection_name, *, user=_UNSET_USER, owner_loader=None, admin_management=False):
    """按当前登录或工作流身份检查资源所有权。"""
    if user is _UNSET_USER:
        user = _manager_user(request)
    if request.cookies.get(config.MANAGER_COOKIE_NAME) and not user:
        return JSONResponse({"success": False, "error": "管理台账号未获批准或已停用", "error_code": "UNAUTHORIZED"}, status_code=401)
    if admin_management and user and user.get('is_admin'):
        return None
    if is_internal_collection(collection_name):
        return JSONResponse({"success": False, "error": "仅管理员可管理系统索引",
                             "error_code": "FORBIDDEN"}, status_code=403)
    name = _resolve_collection_name(collection_name)
    if name.lower().startswith(ABAO_COLLECTION_PREFIX):
        return JSONResponse({"success": False, "error": "请通过 A宝投喂知识"}, status_code=403)
    if name in PUBLIC_COLLECTIONS:
        return JSONResponse({"success": False, "error": "请通过知识库维护该集合", "error_code": "FORBIDDEN"}, status_code=403)
    if not user:
        return None
    owner = (owner_loader or ManagerUserService().ensure_collection_owner)(name)
    if user.get('is_admin') or owner == user.get('username'):
        return None
    return JSONResponse({"success": False, "error": "无权修改其他用户创建的 collection", "error_code": "FORBIDDEN"}, status_code=403)


def _manager_cookie_guard(request: Request):
    token = request.cookies.get(config.MANAGER_COOKIE_NAME)
    if token and not _manager_user(request):
        raise HTTPException(status_code=401, detail="管理台账号未获批准或已停用")


def _web_scope():
    resources = current_resources()
    return resources is not None and resources.kind == 'web'


async def _manager_user_async(request):
    return await call_service(aapproved_manager_user if _web_scope() else _manager_user, request)


async def _manager_cookie_guard_async(request: Request):
    token = request.cookies.get(config.MANAGER_COOKIE_NAME)
    if token and not await _manager_user_async(request):
        raise HTTPException(status_code=401, detail="管理台账号未获批准或已停用")


async def _collection_write_check_async(request, collection_name, *, admin_management=False):
    if not _web_scope():
        if not admin_management:
            return await call_service(_collection_write_check, request, collection_name)
        return await call_service(_collection_write_check, request, collection_name, admin_management=True)
    user = await _manager_user_async(request)
    return await run_user_operation(lambda service: _collection_write_check(
        request, collection_name, user=user, owner_loader=service.ensure_collection_owner,
        admin_management=admin_management))


async def _collection_owner(method, *args):
    if _web_scope():
        return await run_user_operation(lambda service: getattr(service, method)(*args))
    return await call_service(lambda: getattr(ManagerUserService(), method)(*args))


async def _file_storage():
    return AsyncFileStorageService() if _web_scope() else await call_service(FileStorageService)


async def _import_option(key, default, legacy):
    if _web_scope():
        return int((await aget_app_config()).get(key, default))
    return await call_service(legacy)


async def _import_state_call(method, *args, **kwargs):
    if _web_scope():
        state = AsyncImportState(_IMPORT_TASK_PREFIX, _IMPORT_SLOT_KEY, _IMPORT_TASK_TTL,
                                 durable=os.getenv('MYAI_PROCESS_ROLE') in {'web', 'job'})
        if method == 'acquire':
            timeout = await _import_option('import_task_timeout', config.IMPORT_TASK_TIMEOUT, _import_task_timeout)
            return await state.acquire(*args, timeout)
        return await getattr(state, method)(*args, **kwargs)
    legacy = {'get': _get_import_task, 'create': _create_import_task, 'acquire': _acquire_import_slot,
              'release': _release_import_slot, 'update': _update_import_task, 'mark_failed': _mark_import_task_failed}
    return await call_service(legacy[method], *args, **kwargs)


chroma_router = APIRouter(
    prefix='/myai/apijson/chromadb',
    dependencies=[Depends(_manager_cookie_guard_async)],
)


def _chunk_option(form, name, default):
    try:
        value = int(str(form.get(name) or default).strip())
    except (TypeError, ValueError) as exc:
        raise InvalidRequestException(f'{name} 必须是整数') from exc
    if value < 0 or value > 100000 or (name == 'chunk_size' and value == 0):
        raise InvalidRequestException(f'{name} 参数无效')
    return value


def _import_max_file_bytes():
    return int(get_app_config().get('import_max_file_bytes', config.IMPORT_MAX_FILE_BYTES))


def _resolve_collection_name(collection_name):
    """统一解析 collection_name，空值时回退到默认集合。"""
    return resolve_collection_name(collection_name)


# Retain historical helper exports for callers of the view module.
_created_at = document_listing._created_at
_select_documents = document_listing._select_documents
_keyword_match = document_listing._keyword_match
_first_query_values = document_listing._first_query_values


async def _read_collection_scope(request, collection_name):
    user = await _manager_user_async(request)
    admin = bool(user and user.get("is_admin"))
    if not admin and is_internal_collection(collection_name):
        raise HTTPException(status_code=403, detail="仅管理员可查看系统索引")
    name = resolve_collection_name(collection_name, allow_internal=admin)
    username = user.get("username") if user else None
    if not admin:
        await call_service(_verify_collection_scope, username, name)
    return username, name, admin


def _verify_collection_scope(username, name):
    scope = resolve_owner_scope(username, [name], include_public=True)
    if not scope.collections:
        raise HTTPException(status_code=403, detail="无权检索该集合")


def _published_ids(name):
    if name in PUBLIC_COLLECTIONS:
        return published_knowledge_ids(get_database(), [name])[name]
    from models.rag.vector_sources import ready_vector_sources
    return ready_vector_sources(get_database(), [name])[name]


def _candidate_visible(name, chunk_id, metadata, published):
    if name in PUBLIC_COLLECTIONS:
        return is_published_knowledge_chunk(chunk_id, metadata, published)
    from models.rag.vector_sources import vector_chunk_visible
    return vector_chunk_visible(metadata, published)


def _open_vector_collection(name):
    if is_internal_collection(name):
        return open_existing_chroma_db(name, allow_internal=True)
    return open_existing_chroma_db(name)


def _get_vector_collection(name):
    if is_internal_collection(name):
        return _open_vector_collection(name)
    return get_chroma_db(name)


def _list_documents(username, name, search_text, search_mode, requested_page, requested_page_size, admin=False):
    db = _open_vector_collection(name)
    if admin:
        return document_listing.list_documents(
            db, search_text, search_mode, requested_page, requested_page_size, _DOCUMENT_SEARCH_MAX_RESULTS,
        )
    published = _published_ids(name)
    result = document_listing.list_documents(
        db, search_text, search_mode, requested_page, requested_page_size,
        _DOCUMENT_SEARCH_MAX_RESULTS,
        allowed=lambda chunk_id, metadata: _candidate_visible(name, chunk_id, metadata, published),
    )
    _verify_collection_scope(username, name)
    current = _published_ids(name)
    removed = published.items() - current.items() if isinstance(published, dict) else published - current
    if removed:
        raise HTTPException(status_code=409, detail="集合已更新，请重试")
    return result


@chroma_router.post('/check')
def health_check():
    """健康检查接口，验证 ChromaDB 服务是否可达。"""
    return {"status": "healthy", "message": "ChromaDB API is running"}


def _write_unmanaged_documents(collection_name, documents, ids, metadatas, *, update=False):
    db = _get_vector_collection(collection_name)
    existing = db.get_documents_by_ids(ids)
    if any((metadata or {}).get("source_managed") for metadata in existing.get("metadatas") or []):
        raise HTTPException(status_code=409, detail="请重新导入源文件以更新索引")
    if any((metadata or {}).get("source_managed") for metadata in metadatas or []):
        raise HTTPException(status_code=400, detail="文件索引状态由导入任务管理")
    operation = db.update_documents if update else db.add_documents
    operation(documents, ids, metadatas)


@chroma_router.post('/add')
async def add_documents(request: Request):
    """批量新增或覆盖写入文档，要求 documents 与 ids 等长。"""
    data = await RequestValidator.json_body(request)
    collection_name = data.get('collection_name', None)
    if (denied := await _collection_write_check_async(request, collection_name, admin_management=True)):
        return denied

    documents = RequestValidator.required_list(
        data, 'documents', "缺少必需字段: documents, ids (metadatas 可选)")
    ids = RequestValidator.required_list(
        data, 'ids', "缺少必需字段: documents, ids (metadatas 可选)")
    metadatas = data.get('metadatas')
    RequestValidator.same_length(documents, ids, 'documents', 'ids')

    if metadatas is None:
        metadatas = [{} for _ in documents]
    created_at = time.time_ns()
    metadatas = [dict(metadata or {}, _manager_created_at=created_at + index)
                 for index, metadata in enumerate(metadatas)]
    await call_service(_write_unmanaged_documents, collection_name, documents, ids, metadatas)

    return JSONResponse({
        "success": True,
        "message": f"成功添加 {len(documents)} 个文档",
        "count": len(documents),
        "collection_name": resolve_collection_name(collection_name, allow_internal=True)
    }, status_code=201)


@chroma_router.post('/import')
async def import_documents(request: Request):
    """接收上传文档并异步执行解析、去重和向量写入。"""
    return await submit_document_upload(request)


async def submit_document_upload(request, *, abao_username=None):
    try:
        content_length = request.headers.get('content-length')
        if content_length:
            try:
                if int(content_length) > await _import_option('import_max_file_bytes', config.IMPORT_MAX_FILE_BYTES, _import_max_file_bytes):
                    raise InvalidRequestException('上传文件超过大小限制')
            except ValueError as exc:
                raise InvalidRequestException('Content-Length 无效') from exc
        async with request.form() as form:
            upload = form.get('file')
            if not isinstance(upload, UploadFile):
                logger.warning("文档导入失败：请求中没有有效文件")
                return JSONResponse({"success": False, "error": "请选择要导入的文件"}, status_code=400)
            filename = upload.filename or '未命名文件'
            chunk_size = _chunk_option(form, 'chunk_size', CHUNK_SIZE)
            chunk_overlap = _chunk_option(form, 'chunk_overlap', CHUNK_OVERLAP)
            if chunk_overlap >= chunk_size:
                raise InvalidRequestException('chunk_overlap 必须小于 chunk_size')
            if abao_username is None:
                collection_name = str(form.get('collection_name') or '').strip()
                if (denied := await _collection_write_check_async(request, collection_name)):
                    return denied
                resolved_collection = _resolve_collection_name(collection_name)
            else:
                resolved_collection = await call_service(personal_collection_name, abao_username)
                if not resolved_collection:
                    return JSONResponse({"success": False, "error": "登录会话已变化"}, status_code=401)
                if not _COLLECTION_NAME_RE.fullmatch(resolved_collection) or len(resolved_collection) > 90:
                    raise InvalidRequestException("登录名无法用作 A宝知识集合名称")
            max_file_bytes = await _import_option('import_max_file_bytes', config.IMPORT_MAX_FILE_BYTES, _import_max_file_bytes)
            file_data = await upload.read(max_file_bytes + 1)
            if not file_data:
                raise InvalidRequestException('上传文件不能为空')
            if len(file_data) > max_file_bytes:
                raise InvalidRequestException('上传文件超过大小限制')
            if abao_username is None:
                try:
                    await call_service(validate_upload, filename, file_data)
                except ValueError as exc:
                    raise InvalidRequestException(str(exc)) from exc
            elif not await _claim_abao_collection(resolved_collection, abao_username):
                return JSONResponse({"success": False, "error": "A宝知识集合名称已被占用"}, status_code=409)
            return await await_complete(_submit_import(request, filename, file_data, upload.content_type,
                                                       resolved_collection, chunk_size, chunk_overlap,
                                                       abao_username=abao_username))
    except InvalidRequestException as exc:
        return JSONResponse({"success": False, "error": str(exc)}, status_code=400)


async def _submit_import(request, filename, file_data, content_type, resolved_collection, chunk_size, chunk_overlap,
                         *, abao_username=None):
    task_id = uuid.uuid4().hex
    if not await _import_state_call('acquire', task_id):
        return JSONResponse({"success": False, "error": "已有文档正在导入，请等待完成后再试"}, status_code=409)
    try:
        manager_user = await _manager_user_async(request) if abao_username is None else None
        created_by = abao_username or (manager_user.get('username') if manager_user else 'api')
        source_file = await call_service((await _file_storage()).save_bytes,
            file_data,
            filename,
            content_type,
            created_by=created_by,
            source='vector_import',
            collection_name=resolved_collection,
            **({'file_id': task_id} if abao_username else {}),
        )
    except FileStorageError as exc:
        await _import_state_call('release', task_id)
        raise InvalidRequestException(str(exc)) from exc
    except Exception:
        await _import_state_call('release', task_id)
        raise
    filename = source_file.get('filename') or source_file.get('original_name') or filename
    try:
        task_state = {
            'status': 'queued', 'filename': filename, 'file': source_file,
            'file_id': source_file['file_id'], 'processed': 0,
            'total': 0, 'imported': 0, 'skipped': 0, 'error': None,
            'collection_name': resolved_collection,
            'created_at': time.time(), 'started_at': None,
        }
        if os.getenv('MYAI_PROCESS_ROLE') == 'web':
            await _import_state_call('create', task_id, task_state,
                                    chunk_size=chunk_size, chunk_overlap=chunk_overlap)
        else:
            await _import_state_call('create', task_id, task_state)
    except Exception:
        await _cleanup_failed_import(task_id, source_file, created_by)
        raise
    try:
        if os.getenv('MYAI_PROCESS_ROLE') != 'web':
            await call_service(_start_import_process, task_id, filename, file_data, resolved_collection, chunk_size, chunk_overlap)
    except Exception as exc:
        logger.exception('文档导入进程启动失败：task_id=%s file=%s', task_id, filename)
        try:
            await _import_state_call('update', task_id, status='failed', error=f'{type(exc).__name__}: {exc}')
        finally:
            await _cleanup_failed_import(task_id, source_file, created_by)
        return JSONResponse({"success": False, "error": "文档导入进程启动失败"}, status_code=500)
    logger.info("文档导入任务已创建：task_id=%s file=%s size=%d collection=%s",
                task_id, filename, len(file_data), resolved_collection)
    return JSONResponse({"success": True, "task_id": task_id, "status": "queued", "file": source_file}, status_code=202)


async def _cleanup_failed_import(task_id, source_file, created_by):
    try:
        await _import_state_call('release', task_id)
    finally:
        try:
            await call_service((await _file_storage()).delete_file, source_file['file_id'], username=created_by, is_admin=True)
        except Exception:
            logger.exception('清理导入源文件失败：task_id=%s file_id=%s', task_id, source_file['file_id'])


def _delete_import_source_files(collection_name, source_import_key=None, *, service=None):
    """Remove File Manager rows for imported sources no longer present in Chroma."""
    service = service or FileStorageService()
    offset = 0
    candidates = []
    while True:
        result = service.list_files(
            is_admin=True, source='vector_import', collection_name=collection_name,
            limit=100, offset=offset,
        )
        files = result.get('files') or []
        for source_file in files:
            if source_import_key and _source_import_key(
                source_file.get('original_name'), source_file.get('sha256'),
            ) != source_import_key:
                continue
            candidates.append(source_file)
        if len(files) < 100:
            break
        offset += len(files)
    for source_file in candidates:
        file_id = source_file.get('file_id')
        if source_file.get('common_download'):
            continue
        if not service.delete_file(file_id, is_admin=True, preserve_common_download=True):
            current = service.get_file(file_id, allow_missing=True)
            if current and current.get('common_download'):
                continue
            raise RuntimeError(f'清理向量导入文件元数据失败: {file_id}')


async def _delete_import_sources(collection_name, source_import_key=None):
    if _web_scope():
        service = AsyncFileStorageService()
        return await await_complete(service.run_storage_operation(lambda native:
            _delete_import_source_files(collection_name, source_import_key, service=native)))
    if source_import_key is None:
        return await call_service(_delete_import_source_files, collection_name)
    return await call_service(_delete_import_source_files, collection_name, source_import_key)


@chroma_router.post('/import/status')
async def import_status(request: Request, payload: dict = Body(default={})):
    return await get_import_status(request, payload)


async def get_import_status(request, payload, *, abao_only=False):
    task_id = str(payload.get('task_id') or '').strip()
    task = await _import_state_call('get', task_id)
    if not task:
        return JSONResponse({"success": False, "error": "导入任务不存在或已过期"}, status_code=404)
    name = task.get('collection_name') or ''
    private = name.lower().startswith(ABAO_COLLECTION_PREFIX)
    if abao_only and not private:
        return JSONResponse({"success": False, "error": "导入任务不存在或已过期"}, status_code=404)
    if private:
        user = await _manager_user_async(request)
        username = user.get('username') if user else None
        if not username or name != await call_service(personal_collection_name, username) or (task.get('file') or {}).get('created_by') != username:
            return JSONResponse({"success": False, "error": "导入任务不存在或已过期"}, status_code=404)
    started_at = task.get('started_at') or task.get('created_at')
    timeout = await _import_option('import_task_timeout', config.IMPORT_TASK_TIMEOUT, _import_task_timeout)
    if os.getenv('MYAI_PROCESS_ROLE') != 'web' and task.get('status') in {'queued', 'processing'} and started_at and time.time() - started_at > timeout:
        await _import_state_call('mark_failed', task_id, f'导入超时（超过 {timeout} 秒）')
        task = await _import_state_call('get', task_id)
    if private and task.get('status') == 'failed':
        task['error'] = _ABAO_IMPORT_ERROR
    task['success'] = True
    return task


_ABAO_IMPORT_ERROR = '文档解析或入库失败，请检查文件格式和内容'
_ACTIVE_IMPORT_STATES = {'queued', 'processing'}


def _abao_ready_sources(collection):
    from models.rag.vector_sources import ready_vector_sources
    return ready_vector_sources(get_database(), [collection])[collection]


async def _abao_import_task(file_id, legacy_task=None):
    # New private imports use the same ID for the source file and the job.
    if legacy_task and legacy_task.get('file_id') == file_id:
        return legacy_task
    task = await _import_state_call('get', file_id)
    return task if task and task.get('file_id') == file_id else {}


def _active_legacy_import():
    task_id = get_redis().get(_IMPORT_SLOT_KEY)
    if isinstance(task_id, bytes):
        task_id = task_id.decode('ascii')
    return _get_import_task(task_id) if task_id else None


async def list_abao_imports(username, offset):
    collection = await call_service(personal_collection_name, username)
    if not collection:
        return {'success': True, 'files': [], 'total': 0}
    service = await _file_storage()
    result = await call_service(service.list_files, username=username, created_by=username, source='vector_import',
                                collection_name=collection, limit=20, offset=offset)
    if not result['files']:
        return {'success': True, 'files': [], 'total': result['total']}
    ready = await call_service(_abao_ready_sources, collection)
    legacy_task = await call_service(_active_legacy_import)
    files = []
    for item in result['files']:
        file_id = item['file_id']
        status = ('completed' if file_id in ready else
                  (await _abao_import_task(file_id, legacy_task)).get('status', 'unknown'))
        if status == 'completed' and file_id not in ready:
            status = 'unknown'
        files.append({key: item[key] for key in ('file_id', 'original_name', 'created_at', 'size_bytes', 'download_url')}
                     | {'status': status, 'error': _ABAO_IMPORT_ERROR if status == 'failed' else None})
    return {'success': True, 'files': files, 'total': result['total']}


async def change_abao_import(request, username, file_id, *, retry=False):
    collection = await call_service(personal_collection_name, username)
    service = await _file_storage()
    try:
        file_id = FileStorageService._validate_file_id(file_id)
        source = await call_service(service.get_file, file_id, allow_missing=True)
    except FileStorageError:
        source = None
    if (not collection or not source or source.get('source') != 'vector_import'
            or source.get('created_by') != username or source.get('collection_name') != collection):
        return JSONResponse({'success': False, 'error': '投喂资料不存在'}, status_code=404)
    legacy_task = await call_service(_active_legacy_import)
    task = await _abao_import_task(file_id, legacy_task)
    active = task.get('status') in _ACTIVE_IMPORT_STATES
    if not active and os.getenv('MYAI_PROCESS_ROLE') in {'web', 'job'}:
        from models.vector.import_queue import file_has_active_import
        active = await call_service(file_has_active_import, file_id)
    if active:
        return JSONResponse({'success': False, 'error': '资料正在导入，请等待任务结束'}, status_code=409)
    if retry:
        if file_id in await call_service(_abao_ready_sources, collection):
            return JSONResponse({'success': False, 'error': '资料已可引用，无需重试'}, status_code=409)
        limit = await _import_option('import_max_file_bytes', config.IMPORT_MAX_FILE_BYTES, _import_max_file_bytes)
        if source['size_bytes'] > limit:
            return JSONResponse({'success': False, 'error': '源文件超过当前导入大小限制'}, status_code=400)
        try:
            payload = await call_service(service.read_bytes, file_id)
        except FileStorageError:
            return JSONResponse({'success': False, 'error': '源文件已不可用，请重新上传'}, status_code=409)
        return await _submit_import(request, source['original_name'], payload, source['media_type'],
                                    collection, CHUNK_SIZE, CHUNK_OVERLAP, abao_username=username)
    if source.get('common_download'):
        return JSONResponse({'success': False, 'error': '请先取消常用下载设置'}, status_code=409)
    await call_service(delete_source_index, file_id, source, collection, open_existing_chroma_db)
    try:
        deleted = await call_service(service.delete_file, file_id, username=username, expected_source='vector_import')
    except PermissionError:
        deleted = False
    if not deleted and await call_service(service.get_file, file_id, allow_missing=True):
        return JSONResponse({'success': False, 'error': '资料已停止参与检索，原文件暂未清理，请重试'}, status_code=409)
    return {'success': True}


@chroma_router.post('/import/delete')
async def delete_import_file(request: Request):
    """删除向量导入源文件及其索引，兼容旧调用的同步参数。"""
    data = await RequestValidator.json_body(request)
    file_id = RequestValidator.required_str(data, 'file_id')
    collection_name = RequestValidator.required_str(data, 'collection_name')
    sync_documents = data.get('sync_documents', False)
    if not isinstance(sync_documents, bool):
        raise InvalidRequestException('sync_documents 必须是布尔值')
    resolved_collection = _resolve_collection_name(collection_name)
    if (denied := await _collection_write_check_async(request, resolved_collection)):
        return denied
    manager_user = await _manager_user_async(request)
    if not manager_user:
        return JSONResponse({"success": False, "error": "未登录"}, status_code=401)
    service = await _file_storage()
    try:
        source_file = await call_service(service.get_file, file_id)
    except FileStorageError as exc:
        return JSONResponse({"success": False, "error": str(exc)}, status_code=400)
    if not source_file:
        return JSONResponse({"success": False, "error": "文件不存在"}, status_code=404)
    if source_file.get('source') != 'vector_import':
        return JSONResponse({"success": False, "error": "该文件不是向量数据库导入文档"}, status_code=409)
    if source_file.get('collection_name') != resolved_collection:
        return JSONResponse({"success": False, "error": "文件不属于当前 collection"}, status_code=409)

    if not manager_user.get('is_admin') and source_file.get('created_by') != manager_user.get('username'):
        return JSONResponse({"success": False, "error": "无权删除该文件"}, status_code=403)

    if os.getenv("MYAI_PROCESS_ROLE") == "web":
        from models.vector.import_queue import file_has_active_import
        if await call_service(file_has_active_import, file_id):
            return JSONResponse({"success": False, "error": "文件正在导入，请等待任务结束后删除"}, status_code=409)

    deleted_count = await call_service(delete_source_index, file_id, source_file, resolved_collection, get_chroma_db)
    try:
        file_deleted = await call_service(service.delete_file,
            file_id,
            username=manager_user.get('username'),
            is_admin=bool(manager_user.get('is_admin')),
            preserve_common_download=True,
        )
    except PermissionError as exc:
        return JSONResponse({"success": False, "error": str(exc)}, status_code=403)
    file_preserved = False
    if not file_deleted:
        current = await call_service(service.get_file, file_id, allow_missing=True)
        if not current or not current.get('common_download'):
            return JSONResponse({"success": False, "error": "文件不存在"}, status_code=404)
        file_preserved = True
    return {
        'success': True,
        'file_deleted': bool(file_deleted),
        'file_preserved': file_preserved,
        'collection_name': resolved_collection,
        'documents_deleted': deleted_count,
    }


@chroma_router.post('/list')
async def get_all_documents(request: Request):
    """获取当前 collection 下的全部文档、ID 和元数据。"""
    data = await RequestValidator.json_body(request, allow_empty=True)
    collection_name = data.get('collection_name', None) if data else None
    search_text = str(data.get('search_text') or '').strip() if data else ''
    search_mode = str(data.get('search_mode') or 'keyword').strip().lower() if data else 'keyword'
    if search_mode not in {'keyword', 'semantic'}:
        raise InvalidRequestException('search_mode 必须是 keyword 或 semantic')

    if data and ('page' in data or 'page_size' in data):
        page = RequestValidator.positive_int(data, 'page', 1)
        page_size = min(RequestValidator.positive_int(data, 'page_size', 20), 100)
    else:
        page = page_size = None

    username, name, admin = await _read_collection_scope(request, collection_name)
    page, page_size, total, result = await call_service(
        _list_documents, username, name, search_text, search_mode, page, page_size, admin,
    )

    return {
        "success": True,
        "count": len(result.get('ids', [])),
        "total": total,
        "page": page,
        "page_size": page_size,
        "search_text": search_text,
        "search_mode": search_mode,
        "collection_name": name,
        "data": {
            "ids": result.get('ids', []),
            "documents": result.get('documents', []),
            "metadatas": result.get('metadatas', [])
        }
    }


@chroma_router.post('/get')
async def get_document_by_id(request: Request):
    """根据文档 ID 获取单条文档内容。"""
    data = await RequestValidator.json_body(request)
    doc_id = RequestValidator.required_field(data, 'doc_id')
    collection_name = data.get('collection_name', None)
    reference_view = data.get('reference_view') is True
    reference_revision = data.get('reference_revision') if reference_view else None

    username, name, admin = await _read_collection_scope(request, collection_name)
    if reference_view and admin:
        await call_service(_verify_collection_scope, username, name)
    result = await call_service(lambda: _open_vector_collection(name).get_document_by_id(doc_id))
    if reference_view or not admin:
        await call_service(_verify_collection_scope, username, name)
    if (reference_view or not admin) and result.get('ids'):
        published = await call_service(_published_ids, name)
        metadata = (result.get('metadatas') or [None])[0]
        if not _candidate_visible(name, result['ids'][0], metadata, published):
            result = {}

    if not result.get('ids'):
        return JSONResponse({"error": f"未找到 ID 为 {doc_id} 的文档"}, status_code=404)

    document = (result.get('documents') or [None])[0]
    metadata = (result.get('metadatas') or [None])[0]
    if reference_view:
        from agent.privacy import mask_sensitive
        from models.chat.async_config import get_chat_config as aget_chat_config
        from models.chat.router import get_chat_config

        revision = metadata.get('revision') if metadata else None
        fingerprint = metadata.get('index_fingerprint') if metadata else None
        if reference_revision is not None and reference_revision not in (revision, fingerprint):
            raise HTTPException(status_code=409, detail="向量分块已更新")
        chat_config = await call_service(aget_chat_config if _web_scope() else get_chat_config)
        if chat_config.get('privacy_enabled', False):
            document = mask_sensitive(document)
        metadata = None

    return {
        "success": True,
        "collection_name": name,
        **({"reference_view": True} if reference_view else {}),
        "data": {
            "id": result['ids'][0],
            "document": document,
            "metadata": metadata
        }
    }


@chroma_router.post('/delete')
async def del_document_by_id(request: Request):
    """根据文档 ID 删除指定文档。"""
    data = await RequestValidator.json_body(request)
    doc_id = RequestValidator.required_field(data, 'doc_id')
    collection_name = data.get('collection_name', None)
    sync_vector_document = data.get('sync_vector_document', False)
    if not isinstance(sync_vector_document, bool):
        raise InvalidRequestException('sync_vector_document 必须是布尔值')
    if (denied := await _collection_write_check_async(request, collection_name, admin_management=True)):
        return denied

    resolved_collection = resolve_collection_name(collection_name, allow_internal=True)
    db = await call_service(_get_vector_collection, collection_name)
    source = await call_service(db.get_document_by_id, doc_id)
    metadata = (source.get('metadatas') or [None])[0] if source.get('ids') else None
    if (metadata or {}).get("source_managed"):
        raise HTTPException(status_code=409, detail="请删除对应的导入文件以清理关联索引")
    await call_service(db.delete_document_by_id, doc_id)
    source_deleted = 0
    if sync_vector_document:
        source_deleted = await call_service(lambda: VectorService().delete_documents(resolved_collection, [str(doc_id)]))
    import_key = (metadata or {}).get('source_import_key')
    if not import_key and (metadata or {}).get('source_file') and (metadata or {}).get('source_hash'):
        import_key = _source_import_key(metadata['source_file'], metadata['source_hash'])
    if import_key and not (await call_service(db.get_documents_by_metadata, {'source_import_key': import_key})).get('ids'):
        await _delete_import_sources(resolved_collection, import_key)

    return {
        "success": True,
        "message": f"已删除文档 {doc_id}",
        "collection_name": resolved_collection,
        "source_deleted": source_deleted,
    }


@chroma_router.post('/clear')
async def del_all_documents(request: Request):
    """删除当前 collection 下的全部文档。"""
    data = await RequestValidator.json_body(request, allow_empty=True)
    collection_name = data.get('collection_name', None) if data else None
    if (denied := await _collection_write_check_async(request, collection_name, admin_management=True)):
        return denied

    name = resolve_collection_name(collection_name, allow_internal=True)
    from models.rag.vector_sources import revoke_collection_sources
    await call_service(revoke_collection_sources, name)
    db = await call_service(_get_vector_collection, collection_name)
    await call_service(db.delete_all_documents)
    await _delete_import_sources(name)

    return {
        "success": True,
        "message": "已删除所有文档",
        "collection_name": name
    }


@chroma_router.post('/query')
async def query_documents(request: Request):
    """对当前 collection 执行向量语义检索，可选使用 reranker 重排。"""
    data = await RequestValidator.json_body(request)
    query_text = RequestValidator.required_field(data, 'query_text')
    n_results = RequestValidator.positive_int(data, 'n_results', 5)
    collection_name = data.get('collection_name', None)
    use_reranker = data.get('use_reranker', False)
    if not isinstance(use_reranker, bool):
        raise InvalidRequestException('use_reranker 必须是布尔值')

    username, name, admin = await _read_collection_scope(request, collection_name)
    published = None if admin else await call_service(_published_ids, name)
    db = await call_service(_open_vector_collection, name)
    query_limit = max(n_results, min(n_results * 3, 300)) if name in PUBLIC_COLLECTIONS or published else n_results
    results = await call_service(db.query_documents, [query_text], query_limit)
    ids = (results.get('ids') or [[]])[0]

    formatted_results = []
    if results.get('documents') and results['documents'][0]:
        for i, doc in enumerate(results['documents'][0]):
            metadata = results['metadatas'][0][i] if results.get('metadatas') else None
            chunk_id = ids[i] if i < len(ids) else None
            if not admin and not _candidate_visible(name, chunk_id, metadata, published):
                continue
            formatted_results.append({
                "rank": i + 1,
                "document": doc,
                "distance": float(results['distances'][0][i]) if results.get('distances') else None,
                "metadata": metadata,
            })

    formatted_results = formatted_results[:n_results]
    if use_reranker:
        formatted_results = await call_service(rerank_documents, query_text, formatted_results, n_results)

    if not admin:
        await call_service(_verify_collection_scope, username, name)
        current = await call_service(_published_ids, name)
        if name in PUBLIC_COLLECTIONS:
            formatted_results = [item for item in formatted_results
                                 if (item_id := (item.get("metadata") or {}).get("item_id")) in current
                                 and published.get(item_id) == current[item_id]]
        else:
            from models.rag.vector_sources import vector_chunk_visible
            formatted_results = [item for item in formatted_results
                                 if vector_chunk_visible(item.get("metadata"), current)]

    for rank, result in enumerate(formatted_results, start=1):
        result['rank'] = rank

    return {
        "success": True,
        "query": query_text,
        "collection_name": name,
        "use_reranker": use_reranker,
        "total_results": len(formatted_results),
        "results": formatted_results
    }


@chroma_router.post('/update')
async def update_documents(request: Request):
    """批量更新指定 ID 的文档内容与元数据。"""
    data = await RequestValidator.json_body(request)
    collection_name = data.get('collection_name', None)
    if (denied := await _collection_write_check_async(request, collection_name, admin_management=True)):
        return denied

    documents = RequestValidator.required_list(data, 'documents', "缺少必需字段: documents, ids")
    ids = RequestValidator.required_list(data, 'ids', "缺少必需字段: documents, ids")
    metadatas = data.get('metadatas', [{} for _ in range(len(documents))])
    RequestValidator.same_length(documents, ids, 'documents', 'ids')

    await call_service(_write_unmanaged_documents, collection_name, documents, ids, metadatas, update=True)

    return {
        "success": True,
        "message": f"成功更新 {len(documents)} 个文档",
        "collection_name": resolve_collection_name(collection_name, allow_internal=True)
    }


@chroma_router.post('/count')
async def get_document_count(request: Request):
    """返回当前 collection 的文档总数。"""
    data = await RequestValidator.json_body(request, allow_empty=True)
    collection_name = data.get('collection_name', None) if data else None

    username, name, admin = await _read_collection_scope(request, collection_name)
    _, _, count, _ = await call_service(_list_documents, username, name, "", "keyword", 1, 1, admin)

    return {
        "success": True,
        "count": count,
        "collection_name": name
    }


async def _claim_abao_collection(name, username):
    owner = await _collection_owner('get_collection_owner', name)
    if owner is None:
        exists = await call_service(lambda: any(
            item["name"] == name for item in get_chroma_db().list_collections_with_counts()
        ))
        # The other request may have registered and created it in the meantime.
        if exists:
            owner = await _collection_owner('get_collection_owner', name)
        else:
            owner = await _collection_owner('ensure_collection_owner', name, username)
    return owner == username


@chroma_router.post('/collections/personal')
async def open_personal_collection(request: Request):
    user = await _manager_user_async(request)
    if not user:
        raise HTTPException(status_code=403, detail="无权查看集合")
    username = user["username"]
    name = await call_service(personal_collection_name, username)
    if not name:
        raise HTTPException(status_code=401, detail="登录会话已变化")
    if not _COLLECTION_NAME_RE.fullmatch(name) or len(name) > 90:
        raise InvalidRequestException("登录名无法用作 A宝知识集合名称")
    if not await _claim_abao_collection(name, username):
        raise HTTPException(status_code=409, detail="A宝知识集合名称已被占用")
    await call_service(get_chroma_db, name)
    result = await _collection_catalog(request, user, use_cache=False)
    if not any(item['name'] == name for item in result['collections']):
        raise HTTPException(status_code=503, detail="暂时无法加载个人集合")
    return {**result, "default_collection": name}


@chroma_router.post('/collections')
async def list_collections(request: Request):
    """List the registered collections available to the authenticated user."""
    user = await _manager_user_async(request)
    if not user:
        raise HTTPException(status_code=403, detail="无权查看集合")
    return await _collection_catalog(request, user)


async def _collection_catalog(request, user, *, use_cache=True):
    options = await RequestValidator.json_body(request, allow_empty=True) if user.get("is_admin") else {}
    inventory = isinstance(options, dict) and options.get("include_all") is True

    def loader():
        store = get_chroma_db()
        return store.list_collections_with_counts(include_internal=True) if inventory else store.list_collections_with_counts()

    cache_key = 'collections_inventory' if inventory else 'collections'
    if not use_cache:
        collections = await call_service(loader)
    elif _web_scope():
        collections = await acached_summary(cache_key, 15, loader)
    else:
        collections = await call_service(cached_summary, cache_key, 15, loader)
    result = await _visible_collections(user["username"], [item for item in collections if not item.get("internal")])
    if inventory:
        visible = {item["name"]: item for item in result["collections"]}
        result["collections"] = [visible.get(item["name"], item) for item in collections]
        result["count"] = len(collections)
    return result


async def _visible_collections(username, collections):
    scope = await call_service(resolve_owner_scope, username, [item['name'] for item in collections], include_public=True)
    allowed = set(scope.collections)
    collections = [
        {**item, 'owner_username': '__system__' if item['name'] in PUBLIC_COLLECTIONS else username}
        for item in collections if item['name'] in allowed
    ]
    return {"success": True, "collections": collections, "count": len(collections)}


@chroma_router.post('/collections/create')
async def create_collection(request: Request):
    """创建一个空的 ChromaDB collection。"""
    data = await RequestValidator.json_body(request)
    name = RequestValidator.required_str(data, 'name')
    if not _COLLECTION_NAME_RE.fullmatch(name):
        raise InvalidRequestException("collection 名称只能包含字母、数字、下划线")
    if len(name) > 90:
        raise InvalidRequestException("collection 名称长度不能超过 90")

    if name.lower().startswith(ABAO_COLLECTION_PREFIX):
        raise InvalidRequestException("abao_ 前缀保留给 A宝知识集合")
    existing = await call_service(lambda: {item["name"] for item in get_chroma_db().list_collections_with_counts()})
    if name in existing:
        raise InvalidRequestException(f"collection 已存在: {name}")
    user = await _manager_user_async(request)
    await call_service(get_chroma_db, name)
    if user:
        await _collection_owner('set_collection_owner', name, user.get('username'))
    return {"success": True, "message": f"已创建 collection {name}", "collection_name": name}


@chroma_router.post('/collections/delete')
async def delete_collection(request: Request):
    """删除一个 ChromaDB collection。"""
    data = await RequestValidator.json_body(request)
    name = RequestValidator.required_str(data, 'name')
    if not _EXISTING_COLLECTION_NAME_RE.fullmatch(name):
        raise InvalidRequestException("collection 名称格式无效")
    if len(name) > 90:
        raise InvalidRequestException("collection 名称长度不能超过 90")

    if (denied := await _collection_write_check_async(request, name, admin_management=True)):
        return denied

    user = await _manager_user_async(request)
    from models.rag.vector_sources import revoke_collection_sources
    await call_service(revoke_collection_sources, name)
    if is_internal_collection(name):
        await call_service(delete_chroma_collection, name, allow_internal=True)
    else:
        await call_service(delete_chroma_collection, name)
    await _delete_import_sources(name)
    if user:
        await _collection_owner('delete_collection_owner', name)
    return {"success": True, "message": f"已删除 collection {name}", "collection_name": name}


@chroma_router.post('/sync')
async def sync_documents(request: Request):
    """将 MySQL 中的向量文档同步到 ChromaDB。

    请求参数:
        collection_name: string，可选。指定 collection 时只同步该 collection。
        mode: string，可选，默认 "upsert"。
            "upsert" 增量追加（同 id 覆盖），"overwrite" 先清空 collection 再全量写入。
            注意：传 id 时 mode 只能使用 upsert（overwrite 会清空整个 collection）。
        id: string[]，可选（兼容写法 ids）。传入后只更新/覆盖这些 id 的数据，
            避免每次调用都全量重复提交；不传则同步全部。

    请求示例，只同步指定 id:
        {
          "collection_name": "org_units",
          "mode": "upsert",
          "id": ["1001", "1002"]
        }
    """
    data = await RequestValidator.json_body(request, allow_empty=True)
    collection_name = data.get('collection_name')
    manager_user = await _manager_user_async(request)
    if collection_name is None and manager_user and not manager_user.get('is_admin'):
        return JSONResponse({"success": False, "error": "普通用户只能同步自己创建的 collection", "error_code": "FORBIDDEN"}, status_code=403)
    if collection_name is not None and (denied := await _collection_write_check_async(request, collection_name)):
        return denied

    # "upsert" 增量追加（同 id 覆盖），"overwrite" 先清空 collection 再全量写入
    mode = data.get("mode", "upsert")

    # 可选：只更新/覆盖指定 id 的数据，避免全量重复提交；兼容 id/ids 两种写法
    ids = data.get("id", data.get("ids"))
    if ids is not None and not isinstance(ids, list):
        raise InvalidRequestException("id 必须是列表")

    result = await call_service(lambda: VectorService().sync(collection_name=collection_name, mode=mode, ids=ids))

    return {
        "success": True,
        "synced": result['synced'],
        "collections": result['collections'],
        "source_table": result.get("source_table"),
    }


@chroma_router.post('/prepare')
async def prepare_vector_documents(request: Request):
    """
    从业务表或 SELECT 查询生成 myai_vector_documents 中间表数据。

    接口地址:
        POST /myai/apijson/chromadb/prepare
        Content-Type: application/json

    功能:
        读取 source_table 或 query_sql 的查询结果，按字段映射写入
        myai_vector_documents(id, collection_name, document, metadata)。
        本接口先准备中间表数据，默认会继续同步到 ChromaDB。

    请求参数:
        source_table: string，和 query_sql 二选一。来源表名，只允许字母、数字、下划线。
        query_sql: string，和 source_table 二选一。只允许 SELECT，不能包含分号。
        id_field: string，必填。查询结果中作为全局唯一的 myai_vector_documents.id 的字段；不同 collection 不得重复。
        collection_name: string，和 collection_field 二选一。固定 collection 名称。
        collection_field: string，和 collection_name 二选一。从结果字段读取 collection 名称。
        document_field: string，和 document_fields 二选一。单字段写入 document。
        document_fields: string[]、object 或 object[]，和 document_field 二选一。
            推荐使用 {"源字段名": "中文标签"}，多字段按“中文标签: 字段值”换行拼接。
        metadata_fields: string[] 或 object，可选。数组表示 metadata key 和字段名相同；
            object 表示自定义 metadata key 到源字段名的映射。
        sync_after_prepare: bool，可选，默认 true。写入 MySQL 后是否同步到 ChromaDB。
        sync_mode: string，可选，默认 "upsert"。同步模式，支持 "upsert" 或 "overwrite"。

    请求示例 1，按表导入:
        {
          "source_table": "org_units",
          "id_field": "org_id",
          "collection_name": "org_units",
          "document_fields": [{
            "org_name": "组织名称",
            "org_type": "组织类型",
            "province_name": "省份名称",
            "city_name": "地市名称",
            "county_name": "区县名称",
            "parent_name": "上级组织",
            "full_path": "组织路径"
          }],
          "metadata_fields": [
            "org_id",
            "org_name",
            "org_type",
            "level",
            "parent_id",
            "province_name",
            "city_name",
            "county_name",
            "full_path"
          ]
        }

    请求示例 2，按 SQL 导入并重命名 metadata key:
        {
          "query_sql": "select org_no, org_name, org_type, parent_org_no, city_name, county_name, concat(city_name, ' > ', county_name, ' > ', org_name) as org_path from org_units where enabled = 1",
          "id_field": "org_no",
          "collection_name": "org_units",
          "document_fields": {
            "org_name": "组织名称",
            "org_type": "组织类型",
            "org_path": "组织路径"
          },
          "metadata_fields": {
            "org_id": "org_no",
            "name": "org_name",
            "type": "org_type",
            "parent_id": "parent_org_no",
            "city": "city_name",
            "county": "county_name",
            "path": "org_path"
          }
        }

    响应示例:
        {
          "success": true,
          "imported": 1004,
          "source_count": 1004,
          "collections": ["org_units"],
          "synced": 1004,
          "synced_collections": ["org_units"]
        }

    单独同步:
        POST /myai/apijson/chromadb/sync
        {
          "collection_name": "org_units",
          "mode": "upsert"
        }
    """
    data = await RequestValidator.json_body(request)
    manager_user = await _manager_user_async(request)
    if manager_user and not manager_user.get('is_admin') and not data.get('collection_name'):
        return JSONResponse({"success": False, "error": "普通用户必须指定自己创建的 collection", "error_code": "FORBIDDEN"}, status_code=403)
    if data.get('collection_name') and (denied := await _collection_write_check_async(request, data.get('collection_name'))):
        return denied

    def prepare():
        from client.mysql_client import MySQLClient
        from models.manager.connections import resolve_data_source
        from models.storage.business_sql import validate_select

        try:
            source = resolve_data_source(data.get('data_source_id'), user=manager_user, purpose='vector')
            statement = VectorService._build_source_sql(data)
            validate_select(statement, source)
        except (ValueError, PermissionError) as exc:
            raise InvalidRequestException(str(exc)) from None
        with MySQLClient.for_source(source) as mysql:
            service = VectorService(mysql_client=mysql)
            result = service.import_to_vector_documents({**data, 'data_source_id': source.id})
        sync_result = {"synced": 0, "collections": []}
        if data.get("sync_after_prepare", True):
            sync_mode = data.get("sync_mode", "upsert")
            synced_collections = []
            synced_total = 0
            for collection_name in result["collections"]:
                item = service.sync(collection_name=collection_name, mode=sync_mode)
                synced_total += item["synced"]
                synced_collections.extend(item["collections"])
            sync_result = {"synced": synced_total, "collections": synced_collections}
        return result, sync_result

    result, sync_result = await call_service(prepare)

    return {
        "success": True,
        "imported": result["imported"],
        "source_count": result["source_count"],
        "collections": result["collections"],
        "synced": sync_result["synced"],
        "synced_collections": sync_result["collections"],
    }

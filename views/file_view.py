"""File manager APIs and authenticated file downloads."""

from sqlalchemy import bindparam
from client.orm_client import ORMClient
from sqlalchemy import select, literal, or_, func
from models.wichat.entities import ChatAttachment, ChatMember, ChatMessage
from models.files.entities import StoredFile
from models.files.wichat_retention import wichat_expiry

import io
import logging
from html import escape
from urllib.parse import quote, parse_qs, urlencode

from fastapi import APIRouter, Body, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from starlette.datastructures import UploadFile
from client.async_resources import current_resources
from utils.async_boundary import call_service

from config import config
from models.document_import.service import extract_chat_text
from models.exceptions import InvalidRequestException
from models.files.preview import file_preview_response
from models.files.storage import FileStorageError
from models.files.async_storage import AsyncFileStorageService
from models.manager.users import ManagerUserService
from models.rag.scope import ABAO_COLLECTION_PREFIX
from utils.manager_auth import approved_manager_user, aapproved_manager_user

logger = logging.getLogger(__name__)
file_router = APIRouter()
file_manager_router = APIRouter(prefix="/myai/apijson/manager/files")
FILE_MANAGER_MAX_UPLOAD_BYTES = 256 * 1024 * 1024


def _image_preview_payload(metadata, data, variant="full"):
    """Return browser-friendly preview bytes while keeping the original blob untouched."""
    media_type = str(metadata.get("media_type") or "application/octet-stream").split(";", 1)[0].lower()
    filename = str(metadata.get("original_name") or "").lower()
    suffix = filename.rsplit(".", 1)[-1] if "." in filename else ""
    image_suffixes = {"png", "jpg", "jpeg", "gif", "webp", "bmp", "tif", "tiff", "heic", "heif", "avif", "svg"}
    if not media_type.startswith("image/") and suffix not in image_suffixes:
        return data, media_type
    if suffix == "svg" and not media_type.startswith("image/"):
        return data, "image/svg+xml"
    # These formats are broadly previewable in Chromium and preserve their
    # native representation. HEIF/TIFF need conversion for browser support.
    needs_conversion = suffix in {"heic", "heif", "tif", "tiff"} or media_type in {"image/heic", "image/heif", "image/tiff"} or not media_type.startswith("image/")
    should_resize = variant == "thumb"
    if not needs_conversion and not should_resize:
        return data, media_type
    try:
        if needs_conversion:
            from pillow_heif import register_heif_opener
            register_heif_opener()
        from PIL import Image, ImageOps

        with Image.open(io.BytesIO(data)) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
            if should_resize:
                image.thumbnail((640, 480), Image.Resampling.LANCZOS)
            output = io.BytesIO()
            image.save(output, format="JPEG", quality=88, optimize=True)
            return output.getvalue(), "image/jpeg"
    except Exception:
        logger.exception("生成文件图片预览失败: %s", metadata.get("file_id"))
        return data, media_type


def _service():
    return AsyncFileStorageService()


def _error(message, status_code=400):
    return JSONResponse({"success": False, "error": message}, status_code=status_code)


def _current_user(request):
    return approved_manager_user(request)


async def _current_user_async(request):
    return await call_service(aapproved_manager_user if current_resources() is not None else _current_user, request)


_UNSET_USER = object()


def _can_access_wichat_file(request, file_id, metadata, mysql=None, *, user=_UNSET_USER):
    if user is _UNSET_USER:
        user = _current_user(request)
    if ((metadata or {}).get('collection_name') or '').lower().startswith(ABAO_COLLECTION_PREFIX):
        return bool(user and metadata.get('created_by') == user.get('username'))
    if not user:
        return False
    if (metadata or {}).get('source') == 'user_avatar':
        return True
    if user.get('is_admin') or metadata.get('created_by') == user.get('username') or metadata.get('common_download'):
        return True
    if metadata.get('source') != 'microchat':
        return False
    client = mysql or ORMClient()
    a, m, x = ChatAttachment.__table__, ChatMember.__table__, ChatMessage.__table__
    rows = client.execute_query(select(literal(1)).select_from(a).join(m, m.c.conversation_id == a.c.conversation_id).join(x, x.c.id == a.c.message_id).where(a.c.file_id == bindparam('p0'), m.c.username == bindparam('p1'), x.c.id > m.c.joined_after, a.c.expired_at.is_(None)).limit(1), (file_id, user.get('username'))) or []
    return bool(rows)


def _is_expired_wichat_attachment(request, file_id, mysql=None, *, user=_UNSET_USER):
    if user is _UNSET_USER:
        user = _current_user(request)
    client = mysql or ORMClient()
    a, m, x, f = ChatAttachment.__table__, ChatMember.__table__, ChatMessage.__table__, StoredFile.__table__
    statement = select(literal(1)).select_from(a).join(m, m.c.conversation_id == a.c.conversation_id).join(
        x,
        x.c.id == a.c.message_id,
    ).outerjoin(
        f,
        f.c.file_id == a.c.file_id,
    ).where(
        a.c.file_id == bindparam('p0'),
        or_(
            a.c.expired_at.is_not(None),
            f.c.file_id.is_(None),
            wichat_expiry(f) <= func.current_timestamp(),
        ),
    )
    if user and not user.get('is_admin'):
        statement = statement.where(m.c.username == bindparam('p1'), x.c.id > m.c.joined_after)
    params = (file_id, user.get('username')) if user and not user.get('is_admin') else (file_id,)
    return bool(client.execute_query(statement.limit(1), params))


async def _check_file_metadata(service, check, request, file_id, *args, user=None):
    if isinstance(service, AsyncFileStorageService):
        return await service.check_metadata(lambda client: check(request, file_id, *args, client, user=user))
    return await call_service(check, request, file_id, *args, getattr(service, 'mysql_client', None))


@file_manager_router.post("/query")
async def list_files(request: Request, payload: dict = Body(default={})):
    user = await _current_user_async(request)
    if not user:
        return _error("未登录", 401)
    q = str(payload.get("q") or "")
    source = str(payload.get("source") or "")
    group_id = str(payload.get("group_id") or "")
    collection_name = str(payload.get("collection_name") or "")
    file_type = str(payload.get("file_type") or "")
    common_download = payload.get("common_download", False)
    if isinstance(common_download, str):
        if common_download.strip().lower() in {"true", "1", "yes", "on"}:
            common_download = True
        elif common_download.strip().lower() in {"false", "0", "no", "off", ""}:
            common_download = False
    if type(common_download) is not bool:
        return _error("common_download 必须是布尔值", 422)
    created_by = str(payload.get("created_by") or "")
    try:
        limit = int(payload.get("limit", 50))
        offset = int(payload.get("offset", 0))
    except (TypeError, ValueError):
        return _error("limit 和 offset 必须是整数", 422)
    limit = max(1, min(limit or 50, 100))
    offset = max(0, offset)
    try:
        result = await call_service(_service().storage_stats,
            user.get("username"), bool(user.get("is_admin")), query=q, source=source,
            group_id=group_id, collection_name=collection_name, file_type=file_type, common_download=common_download, created_by=created_by,
            limit=limit, offset=offset,
        )
        result["success"] = True
        result.update(pageSize=limit, pageNum=offset // limit + 1)
        return result
    except FileStorageError as exc:
        return _error(str(exc), 400)
    except Exception:
        logger.exception("读取文件列表失败")
        return _error("读取文件列表失败", 500)


@file_manager_router.post("/stats")
async def file_stats(request: Request, payload: dict = Body(default={})):
    user = await _current_user_async(request)
    if not user:
        return _error("未登录", 401)
    try:
        if isinstance(payload, dict) and payload.get('summary_only') is True:
            return {'success': True, **await call_service(_service().overview_stats, user.get('username'), bool(user.get('is_admin')))}
        result = await call_service(_service().storage_stats,
            user.get("username"), bool(user.get("is_admin")),
            source=str(payload.get("source") or ""),
            group_id=str(payload.get("group_id") or ""),
            file_type=str(payload.get("file_type") or ""),
        )
        result["success"] = True
        return result
    except FileStorageError as exc:
        return _error(str(exc), 400)
    except Exception:
        logger.exception("读取文件统计失败")
        return _error("读取文件统计失败", 500)


@file_manager_router.post("")
async def upload_file(request: Request):
    user = await _current_user_async(request)
    if not user:
        return _error("未登录", 401)
    content_type = request.headers.get("content-type", "").lower()
    if not content_type.startswith("multipart/form-data"):
        return _error("文件上传必须使用 multipart/form-data", 415)
    try:
        async with request.form() as form:
            upload = next((item for _, item in form.multi_items() if isinstance(item, UploadFile)), None)
            if upload is None:
                return _error("请选择要上传的文件")
            max_upload_bytes = min(int(config.FILE_STORAGE_MAX_BYTES), FILE_MANAGER_MAX_UPLOAD_BYTES)
            data = await upload.read(max_upload_bytes + 1)
            if len(data) > max_upload_bytes:
                return _error(f"单个文件不能超过 {max_upload_bytes / (1024 * 1024):g} MiB")
            source = str(form.get("source") or "upload").strip().lower()
            if source not in {"upload", "chat_upload"}:
                source = "upload"
            group_id = str(form.get("group_id") or "").strip() or None
            remark = str(form.get("remark") or "")
            file = await call_service(_service().save_bytes,
                data,
                upload.filename or "upload.bin",
                upload.content_type,
                created_by=user.get("username"),
                source=source,
                group_id=group_id,
                remark=remark,
            )
        return JSONResponse({"success": True, "file": file}, status_code=201)
    except FileStorageError as exc:
        return _error(str(exc))
    except Exception:
        logger.exception("上传文件失败")
        return _error("上传文件失败", 500)


@file_manager_router.post("/groups/query")
async def list_file_groups(request: Request, payload: dict = Body(default={})):
    user = await _current_user_async(request)
    if not user:
        return _error("未登录", 401)
    try:
        return {"success": True, "groups": await call_service(_service().list_groups, user.get("username"), bool(user.get("is_admin")))}
    except Exception:
        logger.exception("读取文件分组失败")
        return _error("读取文件分组失败", 500)


@file_manager_router.post("/{file_id}/text")
async def read_chat_file_text(request: Request, file_id: str, payload: dict = Body(default={})):
    user = await _current_user_async(request)
    if not user:
        return _error("未登录", 401)
    try:
        service = _service()
        metadata = await call_service(service.get_file, file_id)
        if not metadata:
            if await _check_file_metadata(service, _is_expired_wichat_attachment, request, file_id, user=user):
                return _error("文件已过期", 410)
            return _error("文件不存在", 404)
        if metadata.get("source") != "chat_upload":
            return _error("仅支持读取智能对话附件", 403)
        if not user.get("is_admin") and metadata.get("created_by") != user.get("username"):
            return _error("无权读取其他用户的文件", 403)
        text = await call_service(extract_chat_text, metadata.get("original_name"), await call_service(service.read_bytes, file_id))
        return {"success": True, "text": text}
    except InvalidRequestException as exc:
        return _error(str(exc))
    except FileStorageError as exc:
        return _error(str(exc))
    except Exception:
        logger.warning("智能对话附件无法解析: %s", file_id, exc_info=True)
        return _error("文件解析失败，请确认文件未损坏、未加密且包含可读取文本")


@file_manager_router.delete("/{file_id}")
async def delete_file(request: Request, file_id: str, confirm_common_download: bool = False):
    user = await _current_user_async(request)
    if not user:
        return _error("未登录", 401)
    try:
        service = _service()
        metadata = await call_service(service.get_file, file_id, allow_missing=True)
        if not metadata:
            return _error("文件不存在", 404)
        is_admin = bool(user.get("is_admin"))
        if (metadata.get("collection_name") or "").lower().startswith(ABAO_COLLECTION_PREFIX) and metadata.get("created_by") != user.get("username"):
            return _error("无权删除其他用户的文件", 403)
        if not is_admin and metadata.get("common_download"):
            return _error("常用下载文件仅管理员可删除", 403)
        if metadata.get("common_download") and not confirm_common_download:
            return _error("文件已设为常用下载，可能在其他位置使用；请刷新列表并确认删除", 409)
        if not is_admin and metadata.get("source") not in {"upload", "chat_upload"}:
            return _error("非用户上传文件仅管理员可删除", 403)
        if not is_admin and metadata.get("created_by") != user.get("username"):
            return _error("无权删除其他用户的文件", 403)
        if metadata.get("source") == "knowledge":
            from models.knowledge_base.service import KnowledgeBaseService

            if await call_service(lambda: KnowledgeBaseService().references_file(file_id)):
                return _error("该文件仍关联知识条目，请从知识库删除", 409)
        if metadata.get("source") == "vector_import" and metadata.get("collection_name"):
            from client.chromadb_client import open_existing_chroma_db
            from models.vector.import_queue import file_has_active_import
            from models.vector.source_cleanup import delete_source_index

            if await call_service(file_has_active_import, file_id):
                return _error("文件正在导入，请等待任务结束后删除", 409)
            await call_service(delete_source_index, file_id, metadata,
                               metadata["collection_name"], open_existing_chroma_db)
        deleted = await call_service(service.delete_file,
            file_id, user.get("username"), is_admin,
            preserve_common_download=not confirm_common_download,
        )
    except PermissionError as exc:
        return _error(str(exc), 403)
    except FileStorageError as exc:
        return _error(str(exc), 400)
    if not deleted:
        current = await call_service(service.get_file, file_id, allow_missing=True)
        if current and current.get("common_download") and not confirm_common_download:
            return _error("文件已设为常用下载，可能在其他位置使用；请刷新列表并确认删除", 409)
        return _error("文件不存在", 404)
    if metadata.get("content_missing"):
        return {"success": True, "message": "文件内容已丢失，已删除文件记录"}
    return {"success": True}


@file_manager_router.post("/groups")
async def create_file_group(request: Request):
    user = await _current_user_async(request)
    if not user:
        return _error("未登录", 401)
    try:
        data = await request.json()
        group = await call_service(_service().create_group, data.get("name"), user.get("username"))
        return JSONResponse({"success": True, "group": group}, status_code=201)
    except FileStorageError as exc:
        return _error(str(exc))
    except Exception:
        logger.exception("创建文件分组失败")
        return _error("创建文件分组失败", 500)


@file_manager_router.delete("/groups/{group_id}")
async def delete_file_group(request: Request, group_id: str):
    user = await _current_user_async(request)
    if not user:
        return _error("未登录", 401)
    try:
        deleted = await call_service(_service().delete_group, group_id, user.get("username"), bool(user.get("is_admin")))
    except PermissionError as exc:
        return _error(str(exc), 403)
    except FileStorageError as exc:
        return _error(str(exc))
    if not deleted:
        return _error("文件分组不存在", 404)
    return {"success": True}


@file_manager_router.put("/{file_id}/group")
async def set_file_group(request: Request, file_id: str):
    user = await _current_user_async(request)
    if not user:
        return _error("未登录", 401)
    try:
        data = await request.json()
        await call_service(_service().assign_group, file_id, data.get("group_id"), user.get("username"), bool(user.get("is_admin")))
        return {"success": True}
    except PermissionError as exc:
        return _error(str(exc), 403)
    except FileStorageError as exc:
        return _error(str(exc))
    except Exception:
        logger.exception("更新文件分组失败")
        return _error("更新文件分组失败", 500)


@file_manager_router.put("/{file_id}/remark")
async def update_file_remark(request: Request, file_id: str):
    user = await _current_user_async(request)
    if not user:
        return _error("未登录", 401)
    try:
        data = await request.json()
        remark = await call_service(_service().update_remark,
            file_id, data.get("remark"), user.get("username"), bool(user.get("is_admin"))
        )
        return {"success": True, "remark": remark}
    except PermissionError as exc:
        return _error(str(exc), 403)
    except FileStorageError as exc:
        return _error(str(exc))
    except Exception:
        logger.exception("更新文件备注失败")
        return _error("更新文件备注失败", 500)


@file_manager_router.put("/{file_id}/common-download")
async def update_file_common_download(request: Request, file_id: str):
    user = await _current_user_async(request)
    if not user:
        return _error("未登录", 401)
    try:
        data = await request.json()
        enabled = bool(data.get("enabled"))
        enabled = await call_service(_service().update_common_download,
            file_id, enabled, user.get("username"), bool(user.get("is_admin"))
        )
        return {"success": True, "common_download": enabled}
    except PermissionError as exc:
        return _error(str(exc), 403)
    except FileStorageError as exc:
        return _error(str(exc))
    except Exception:
        logger.exception("更新常用下载设置失败")
        return _error("更新常用下载设置失败", 500)


@file_router.get("/myai/apijson/files/{file_id}/download")
async def download_file(request: Request, file_id: str, inline: bool = False, variant: str = "full"):
    user = await _current_user_async(request)
    if user and ManagerUserService.password_expired(user):
        return _error('密码已到期，请先修改密码', 403)
    service = _service()
    is_public_download = False
    try:
        metadata = await call_service(service.get_file, file_id)
        if not metadata:
            if not user:
                return _error("未授权", 401)
            if await _check_file_metadata(service, _is_expired_wichat_attachment, request, file_id, user=user):
                return _error("文件已过期", 410)
            return _error("文件不存在", 404)
        is_public_download = bool(metadata.get("common_download")) and not (
            (metadata.get("collection_name") or "").lower().startswith(ABAO_COLLECTION_PREFIX)
        )
        if not user and not is_public_download:
            return _error("未授权", 401)
        if not is_public_download and await _check_file_metadata(service, _is_expired_wichat_attachment, request, file_id, user=user):
            return _error("文件已过期", 410)
        if not is_public_download and not await _check_file_metadata(service, _can_access_wichat_file, request, file_id, metadata, user=user):
            return _error("无权访问该文件", 403)
        if not is_public_download and metadata.get("wichat_expired"):
            return _error("文件已过期", 410)
        data = await call_service(service.read_bytes, file_id)
    except FileStorageError as exc:
        if not user and not is_public_download:
            return _error("未授权", 401)
        if not is_public_download and await _check_file_metadata(service, _is_expired_wichat_attachment, request, file_id, user=user):
            return _error("文件已过期", 410)
        return _error(str(exc), 404)
    if inline and variant not in {"thumb", "full"}:
        return _error("预览尺寸无效", 400)
    original_name = str(metadata.get("original_name") or "download.bin")
    response_type = metadata.get("media_type") or "application/octet-stream"
    if inline and original_name.lower().endswith(".pdf"):
        response_type = "application/pdf"
    elif inline and response_type.startswith("image/"):
        data, response_type = await call_service(_image_preview_payload, metadata, data, variant)
    filename = quote(original_name, safe="")
    disposition = "inline" if inline else "attachment"
    headers = {"Content-Disposition": f"{disposition}; filename*=UTF-8''{filename}"}
    if not user:
        headers["Cache-Control"] = "no-store"
    if inline:
        headers.setdefault("Cache-Control", "private, max-age=3600")
    return Response(
        content=data,
        media_type=response_type,
        headers=headers,
    )


@file_router.get("/myai/apijson/manager/files/{file_id}/preview", response_class=Response)
@file_router.get("/myai/manager/files/{file_id}/preview", response_class=HTMLResponse)
async def preview_file(request: Request, file_id: str):
    json_preview = request.url.path.startswith('/myai/apijson/')
    if json_preview:
        params = parse_qs(request.scope.get('query_string', b'').decode())
        params['content'] = ['json']
        request = Request({**request.scope, 'query_string': urlencode(params, doseq=True).encode()})

    def preview_error(message, status_code):
        return _error(message, status_code) if json_preview else HTMLResponse(escape(str(message)), status_code=status_code)

    user = await _current_user_async(request)
    if not user:
        return preview_error("未登录", 401)
    try:
        service = _service()
        metadata = await call_service(service.get_file, file_id)
        if not metadata:
            if await _check_file_metadata(service, _is_expired_wichat_attachment, request, file_id, user=user):
                return preview_error("文件已过期", 410)
            return preview_error("文件不存在", 404)
        if await _check_file_metadata(service, _is_expired_wichat_attachment, request, file_id, user=user):
            return preview_error("文件已过期", 410)
        if not await _check_file_metadata(service, _can_access_wichat_file, request, file_id, metadata, user=user):
            return preview_error("无权访问该文件", 403)

        if metadata.get("wichat_expired"):
            return preview_error("文件已过期", 410)
        filename = str(metadata.get("original_name") or "附件")
        download_url = f"/myai/apijson/files/{quote(file_id, safe='')}/download"
        return await call_service(file_preview_response, request, filename, await call_service(service.file_path, file_id), download_url)
    except InvalidRequestException as exc:
        return preview_error(str(exc), 400)
    except FileStorageError as exc:
        if await _check_file_metadata(service, _is_expired_wichat_attachment, request, file_id, user=user):
            return preview_error("文件已过期", 410)
        return preview_error(str(exc), 404)
    except Exception:
        logger.warning("智能对话附件预览失败: %s", file_id, exc_info=True)
        return preview_error("文件预览失败", 500)

"""Management routes for integration and file imports."""

import json
import logging

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse, StreamingResponse

from client.async_resources import current_resources
from models.scheduler.strategy_queue import run_manual
from models.data_integration.service import DataIntegrationError, DataIntegrationService
from models.data_import.service import DataImportError, DataImportService
from utils.async_boundary import call_service
from utils.manager_auth import aapproved_manager_user, approved_manager_user as _logged_in_user

router = APIRouter()
logger = logging.getLogger(__name__)


def _json_error(message, status_code=400):
    return JSONResponse({"success": False, "error": message}, status_code=status_code)


async def _logged_in_user_async(request):
    if current_resources() is not None:
        return await aapproved_manager_user(request)
    return await call_service(_logged_in_user, request)


def _data_integration_service():
    return DataIntegrationService()


def _data_import_service():
    return DataImportService()


def _can_manage_strategy(user, strategy):
    return bool(
        user and strategy and (
            user.get("is_admin") or strategy.get("created_by") == user.get("username")
        )
    )


def _data_integration_payload(payload):
    if not isinstance(payload, dict):
        raise DataIntegrationError('请求体必须是 JSON 对象')
    from models.data_integration.business import _INPUT_FIELDS

    accepted = _INPUT_FIELDS | {'source_data_source_id', 'target_data_source_id'}
    return {'strategy_name': '', 'source_db': 'mysql', 'target_db': 'mysql',
            'source_table': '', 'target_table': '', **{key: payload[key] for key in accepted if key in payload}}


@router.post("/data-integration/tables")
@router.post("/data-integration/connection")
def manager_data_integration_tables(request: Request, payload: dict = Body(default={})):
    from client.mysql_client import MySQLClient
    from models.manager.connections import resolve_data_source

    user = _logged_in_user(request)
    if not user:
        return _json_error("未登录", 401)
    try:
        purpose = 'integration-write' if payload.get('side') == 'target' else 'integration-read'
        source = resolve_data_source(payload.get('data_source_id'), user=user, purpose=purpose)
        with MySQLClient.for_source(source) as client:
            rows = client.execute_query(
                'SELECT TABLE_NAME AS name FROM information_schema.TABLES WHERE TABLE_SCHEMA = %s',
                (source.settings['schema'],),
            )
            if rows is None:
                return _json_error('无法读取业务数据源', 503)
        allowed = set(source.settings['tables'])
        return {'success': True, 'database': 'mysql', 'connected': True,
                'tables': [row['name'] for row in rows if row['name'] in allowed]}
    except (ValueError, PermissionError) as exc:
        return _json_error(str(exc), 403 if isinstance(exc, PermissionError) else 400)


@router.post("/data-integration/strategies/query")
def manager_data_integration_strategies(request: Request, payload: dict = Body(default={})):
    user = _logged_in_user(request)
    if not user:
        return _json_error("未登录", 401)
    try:
        return {"success": True, "strategies": _data_integration_service().list_strategies()}
    except Exception:
        logger.exception("读取数据集成策略失败")
        return _json_error("读取数据集成策略失败", 500)


@router.post("/data-integration/run")
async def manager_data_integration_run(request: Request):
    user = await _logged_in_user_async(request)
    if not user:
        return _json_error("未登录", 401)
    try:
        data = _data_integration_payload(await request.json())
        from models.data_integration.business import execute_integration
        return await call_service(execute_integration, data, user)
    except DataIntegrationError as exc:
        return _json_error(str(exc))
    except RuntimeError as exc:
        return _json_error(str(exc), 503)
    except ValueError:
        return _json_error("请求格式错误")
    except Exception:
        logger.exception("立即执行数据集成失败")
        return _json_error("立即执行数据集成失败", 500)


@router.post("/data-integration/strategies")
async def manager_data_integration_strategy_create(request: Request):
    user = await _logged_in_user_async(request)
    if not user:
        return _json_error("未登录", 401)
    try:
        data = _data_integration_payload(await request.json())
        strategy = await call_service(lambda: _data_integration_service().create_strategy(user["username"], **data))
        return {"success": True, "strategy": strategy}
    except DataIntegrationError as exc:
        return _json_error(str(exc))
    except RuntimeError as exc:
        return _json_error(str(exc), 503)
    except ValueError:
        return _json_error("请求格式错误")
    except Exception:
        logger.exception("新增数据集成策略失败")
        return _json_error("新增数据集成策略失败", 500)


@router.put("/data-integration/strategies/{strategy_id}")
async def manager_data_integration_strategy_update(request: Request, strategy_id: int):
    user = await _logged_in_user_async(request)
    if not user:
        return _json_error("未登录", 401)
    service = await call_service(_data_integration_service)
    strategy = await call_service(service.get_strategy, strategy_id)
    if not strategy:
        return _json_error("策略不存在", 404)
    if not _can_manage_strategy(user, strategy):
        return _json_error("无权修改其他用户创建的策略", 403)
    try:
        data = _data_integration_payload(await request.json())
        updated = await call_service(service.update_strategy, strategy_id, actor=user, **data)
        if not updated:
            if await call_service(service.get_strategy, strategy_id):
                return _json_error("策略正在执行，无法修改", 409)
            return _json_error("策略不存在", 404)
        return {"success": True, "strategy": updated}
    except DataIntegrationError as exc:
        return _json_error(str(exc))
    except RuntimeError as exc:
        return _json_error(str(exc), 503)
    except ValueError:
        return _json_error("请求格式错误")
    except Exception:
        logger.exception("更新数据集成策略失败")
        return _json_error("更新数据集成策略失败", 500)


@router.delete("/data-integration/strategies/{strategy_id}")
def manager_data_integration_strategy_delete(request: Request, strategy_id: int):
    user = _logged_in_user(request)
    if not user:
        return _json_error("未登录", 401)
    service = _data_integration_service()
    strategy = service.get_strategy(strategy_id)
    if not strategy:
        return _json_error("策略不存在", 404)
    if not _can_manage_strategy(user, strategy):
        return _json_error("无权删除其他用户创建的策略", 403)
    try:
        if not service.delete_strategy(strategy_id):
            if service.get_strategy(strategy_id):
                return _json_error("策略正在执行，无法删除", 409)
            return _json_error("策略不存在", 404)
        return {"success": True}
    except Exception:
        logger.exception("删除数据集成策略失败")
        return _json_error("删除数据集成策略失败", 500)


@router.post("/data-integration/strategies/{strategy_id}/run")
def manager_data_integration_strategy_run(request: Request, strategy_id: int):
    user = _logged_in_user(request)
    if not user:
        return _json_error("未登录", 401)
    service = _data_integration_service()
    strategy = service.get_strategy(strategy_id)
    if not strategy:
        return _json_error("策略不存在", 404)
    if not _can_manage_strategy(user, strategy):
        return _json_error("无权执行其他用户创建的策略", 403)
    result = run_manual(service, 'integration', strategy_id)
    if result is None:
        return JSONResponse(
            {"success": False, "status": "running", "message": "该策略正在执行中"},
            status_code=409,
        )
    return result if result.get("success") else JSONResponse(result, status_code=500)


def _data_import_upload(form):
    upload = form.get("file")
    if not upload or not getattr(upload, "filename", None) or not hasattr(upload, "file"):
        raise DataImportError("请选择 xls、xlsx 或 csv 文件")
    return upload


def _import_target(user, form):
    from models.manager.connections import resolve_data_source
    from models.storage.business_sql import validate_filter

    if form.get('target_db', 'mysql') != 'mysql':
        raise DataImportError('请选择已授权的 MySQL 业务数据源')
    table = form.get('target_table', '')
    try:
        source = resolve_data_source(form.get('target_data_source_id'), user=user, purpose='import')
        condition = DataImportService._normalize_where(form.get('delete_where', ''))
        validate_filter(table, condition, source)
    except (ValueError, PermissionError) as exc:
        raise DataImportError(str(exc)) from None
    return source, table


def _preview_bound_import(user, form, upload):
    from client.mysql_client import MySQLClient
    source, table = _import_target(user, form)
    with MySQLClient.for_source(source) as mysql:
        service = DataImportService(mysql_client=mysql, mysql_schema=source.settings['schema'])
        result = service.preview_file(upload.file, upload.filename, 'mysql', table)
    return {**result, 'target_data_source_id': source.id, 'target_data_source_version': source.version}


@router.post("/data-import/preview")
async def manager_data_import_preview(request: Request):
    user = await _logged_in_user_async(request)
    if not user:
        return _json_error("未登录", 401)
    upload = None
    try:
        form = await request.form()
        upload = _data_import_upload(form)
        return await call_service(_preview_bound_import, user, form, upload)
    except DataImportError as exc:
        return _json_error(str(exc))
    except RuntimeError as exc:
        return _json_error(str(exc), 503)
    finally:
        if upload:
            await upload.close()


@router.post("/data-import/run")
async def manager_data_import_run(request: Request):
    user = await _logged_in_user_async(request)
    if not user:
        return _json_error("未登录", 401)
    upload = None
    try:
        form = await request.form()
        upload = _data_import_upload(form)
        source, table = await call_service(_import_target, user, form)
        if str(source.version) != form.get('target_data_source_version'):
            raise DataImportError('数据源配置已变化，请重新预览后导入')
    except DataImportError as exc:
        if upload:
            await upload.close()
        return _json_error(str(exc))

    def events():
        from client.mysql_client import MySQLClient
        try:
            current, _ = _import_target(user, form)
            if current.version != source.version:
                raise DataImportError('数据源配置已变化，请重新预览后导入')
            with MySQLClient.for_source(current) as mysql:
                service = DataImportService(mysql_client=mysql, mysql_schema=current.settings['schema'])
                for event in service.import_file(upload.file, upload.filename, 'mysql', table,
                                                 form.get('delete_before_write', 'false'),
                                                 form.get('delete_where', ''), form.get('create_table', 'false')):
                    event['target_data_source_id'] = source.id
                    event['target_data_source_version'] = source.version
                    yield f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"
        except DataImportError as exc:
            yield f"data: {json.dumps({'type': 'error', 'success': False, 'message': str(exc)}, ensure_ascii=False)}\n\n"
        except Exception:
            logger.exception('执行数据导入失败')
            yield 'data: {"type":"error","success":false,"message":"执行数据导入失败"}\n\n'
        finally:
            upload.file.close()

    return StreamingResponse(events(), media_type='text/event-stream',
                             headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})

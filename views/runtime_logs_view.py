"""Administrator-only application log snapshot."""

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse

from utils.manager_auth import approved_manager_user, manager_user_has_permission
from utils.runtime_logs import read_application_logs
from utils.runtime_metrics import read_runtime_metrics

runtime_logs_router = APIRouter(prefix='/myai/apijson/manager')


@runtime_logs_router.post('/runtime-logs')
def runtime_logs(request: Request, payload: dict = Body(default={})):
    user = approved_manager_user(request)
    if not user:
        return JSONResponse({'success': False, 'error': '未登录'}, status_code=401)
    if not manager_user_has_permission(user, 'system:runtime-logs'):
        return JSONResponse({'success': False, 'error': '当前角色无权查看运行日志'}, status_code=403)
    try:
        data = read_application_logs()
    except OSError:
        return JSONResponse({'success': False, 'error': '日志文件无法读取，请检查日志目录权限'}, status_code=503)
    return JSONResponse({'success': True, **data, 'metrics': read_runtime_metrics()}, headers={'Cache-Control': 'no-store'})

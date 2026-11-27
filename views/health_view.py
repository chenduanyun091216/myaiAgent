"""Application health-check route."""

from fastapi import APIRouter


health_router = APIRouter(prefix="/myai/apijson")


@health_router.get("/check")
def check_health():
    """确认当前应用服务已启动并可响应请求。"""
    return {"status": 200, "message": "应用服务运行正常"}


@health_router.get('/components')
def component_health():
    """Report startup degradation separately from HTTP liveness."""
    from run import _startup_components
    components = dict(_startup_components)
    return {'status': 'degraded' if 'degraded' in components.values() else 'ready',
            'scope': 'current_worker_startup', 'components': components}

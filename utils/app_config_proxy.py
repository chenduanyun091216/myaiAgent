"""HTTP forwarding for routes configured in Manager application settings."""

import logging

import httpx
from fastapi import Request
from fastapi.responses import JSONResponse, StreamingResponse

from models.manager.config import _parse_proxy_route
from models.manager.async_config import get_app_config
from client.async_resources import current_resources
from utils.async_boundary import await_complete, run_sync_complete, call_service

logger = logging.getLogger(__name__)


class _ProxyStreamingResponse(StreamingResponse):
    def __init__(self, *args, cleanup, **kwargs):
        super().__init__(*args, **kwargs)
        self._cleanup = cleanup

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            await self._cleanup()

_HOP_BY_HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
}


def _route_match(request_path, route_path):
    prefix = route_path.rstrip("/") or "/"
    return request_path == prefix or (prefix == "/" or request_path.startswith(prefix + "/"))


def _find_proxy_route(path, routes):
    matches = []
    for route in routes:
        try:
            parsed = _parse_proxy_route(route.get("request_route"), "请求路由")
            upstream = _parse_proxy_route(route.get("upstream_route"), "映射路由")
        except (AttributeError, ValueError):
            continue
        route_path = parsed.path.rstrip("/")
        if (
            route_path == "/myai/manager"
            or route_path.startswith("/myai/manager/")
            or "/myai/manager".startswith(route_path + "/")
            or route_path == "/myai/apijson/manager"
            or route_path.startswith("/myai/apijson/manager/")
            or "/myai/apijson/manager".startswith(route_path + "/")
        ):
            continue
        if parsed.hostname.lower() == upstream.hostname.lower() and parsed.port == upstream.port:
            continue
        if _route_match(path, parsed.path):
            matches.append((len(parsed.path.rstrip("/")), route, parsed))
    return max(matches, default=None, key=lambda match: match[0])


async def has_configured_proxy_route(path):
    return _find_proxy_route(path, (await call_service(get_app_config)).get("proxy_routes", [])) is not None


def _forward_headers(headers):
    connection_headers = {
        item.strip().lower().encode("ascii")
        for item in headers.get("connection", "").split(",")
        if item.strip()
    }
    blocked = {name.encode("ascii") for name in _HOP_BY_HOP_HEADERS} | connection_headers | {b"host"}
    return [(key, value) for key, value in headers.raw if key.lower() not in blocked]


async def proxy_configured_request(request: Request, path: str):
    match = _find_proxy_route(path, (await call_service(get_app_config)).get("proxy_routes", []))
    if not match:
        return JSONResponse({"detail": "Not Found"}, status_code=404)

    _, route, request_route = match
    upstream_route = _parse_proxy_route(route["upstream_route"], "映射路由")
    suffix = path[len(request_route.path.rstrip("/")):].lstrip("/")
    upstream_path = upstream_route.path.rstrip("/")
    if suffix:
        upstream_path = f"{upstream_path}/{suffix}"
    target_url = httpx.URL(
        f"{upstream_route.scheme}://{upstream_route.netloc}{upstream_path}"
    ).copy_with(query=request.url.query.encode("ascii"))

    resources = current_resources()
    owned = resources is None
    if owned:
        context = await run_sync_complete(httpx.create_ssl_context)
        client = httpx.AsyncClient(timeout=30.0, verify=context, follow_redirects=False)
    else:
        client = await resources.http_client('proxy')
    try:
        upstream_request = client.build_request(
            request.method,
            target_url,
            headers=_forward_headers(request.headers),
            content=request.stream(),
            timeout=30.0,
        )
        upstream_response = await client.send(upstream_request, stream=True)
    except httpx.HTTPError as exc:
        if owned:
            await await_complete(client.aclose())
        logger.warning("配置的接口转发请求失败: %s", type(exc).__name__)
        return JSONResponse({"detail": "上游接口暂时不可用"}, status_code=502)
    except BaseException:
        # Cancellation is not an HTTPError, but still owns the client until send completes.
        if owned:
            await await_complete(client.aclose())
        raise

    cleanup_task = None

    async def close_upstream():
        try:
            await upstream_response.aclose()
        finally:
            if owned:
                await client.aclose()

    async def cleanup():
        import asyncio
        nonlocal cleanup_task
        if cleanup_task is None:
            cleanup_task = asyncio.create_task(close_upstream())
        await await_complete(cleanup_task)

    async def response_body():
        try:
            async for chunk in upstream_response.aiter_raw():
                yield chunk
        finally:
            await cleanup()

    try:
        response_headers = _forward_headers(upstream_response.headers)
        response = _ProxyStreamingResponse(
            response_body(),
            status_code=upstream_response.status_code,
            cleanup=cleanup,
        )
        response.raw_headers = response_headers
        return response
    except BaseException:
        try:
            await cleanup()
        except Exception as exc:
            logger.warning('转发响应构造失败后的清理失败: %s', type(exc).__name__)
        raise

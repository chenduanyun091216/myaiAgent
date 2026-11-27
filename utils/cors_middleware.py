"""CORS middleware driven by the live Manager application configuration."""

import time

from fastapi.middleware.cors import CORSMiddleware

from models.manager.async_config import get_app_config
from utils.async_boundary import call_service


class AppConfigCORSMiddleware:
    def __init__(self, app):
        self.app = app
        self._policy = None
        self._cors_app = None
        self._app_config = None
        self._config_loaded_at = 0.0

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if self._app_config is None or time.monotonic() - self._config_loaded_at >= 5.0:
            self._app_config = await call_service(get_app_config)
            self._config_loaded_at = time.monotonic()
        origins = self._app_config.get("cors_allowed_origins") or []
        if isinstance(origins, str):
            origins = [item.strip() for item in origins.replace(",", "\n").splitlines() if item.strip()]
        wildcard = "*" in origins
        allow_origins = ["*"] if wildcard else list(origins)
        policy = (tuple(allow_origins), not wildcard)
        if policy != self._policy:
            self._cors_app = CORSMiddleware(
                self.app,
                allow_origins=allow_origins,
                allow_credentials=not wildcard,
                allow_methods=["*"],
                allow_headers=["*"],
                expose_headers=["X-Data-Encrypted"],
            )
            self._policy = policy
        scope.setdefault('state', {})['cors_middleware'] = self._cors_app
        await self._cors_app(scope, receive, send)


async def add_cors_exception_headers(request, response):
    """Global 500 responses run outside user middleware; apply the same CORS policy."""
    cors = getattr(request.state, 'cors_middleware', None)
    if cors is not None and request.headers.get('origin'):
        async def capture_headers(message):
            response.raw_headers = message['headers']

        await cors.send({'type': 'http.response.start', 'status': response.status_code,
                         'headers': list(response.raw_headers)}, capture_headers, request.headers)
    return response

import asyncio
import httpx
import os
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from fastapi.responses import Response
from unittest.mock import patch

from models.manager import config as app_config_service
from utils import app_config_proxy


class _AsyncBody(httpx.AsyncByteStream):
    async def __aiter__(self):
        yield b"upstream response"

    async def aclose(self):
        return None


def test_proxy_routes_validate_and_reject_duplicates():
    routes = app_config_service._normalize_proxy_routes([
        {
            "request_route": "127.0.0.1:28081/zhuanfa",
            "upstream_route": "23.45.66.122:18080/zhuanfa/jsonapi",
        }
    ])
    assert routes[0]["request_route"] == "127.0.0.1:28081/zhuanfa"

    for value in (
        [{"request_route": "127.0.0.1:28081/zhuanfa", "upstream_route": "host:80/api"}] * 2,
        [{"request_route": "127.0.0.1/zhuanfa", "upstream_route": "host:80/api"}],
        [{"request_route": "host:80/path?x=1", "upstream_route": "host:80/api"}],
        [{"request_route": "host:80/path", "upstream_route": "user:pass@host:80/api"}],
    ):
        try:
            app_config_service._normalize_proxy_routes(value)
        except ValueError:
            continue
        raise AssertionError(f"expected invalid proxy rules: {value}")


def test_proxy_routes_reject_manager_overlap_and_same_host_port():
    for request_route, upstream_route in (
        ("host:80/jxai", "other:80/api"),
        ("host:80/jxai/apijson/manager", "other:80/api"),
        ("127.0.0.1:28081/proxy", "http://127.0.0.1:28081/api"),
        ("EXAMPLE.com:80/proxy", "example.COM:80/api"),
    ):
        try:
            app_config_service._normalize_proxy_routes([{
                "request_route": request_route, "upstream_route": upstream_route,
            }])
        except ValueError:
            continue
        raise AssertionError(f"expected invalid proxy rule: {request_route}")
    assert app_config_service._normalize_proxy_routes([{
        "request_route": "127.0.0.1:28081/proxy",
        "upstream_route": "127.0.0.1:28082/api",
    }])


def test_existing_manager_proxy_rule_cannot_bypass_auth():
    with patch.object(app_config_proxy, "get_app_config", return_value={"proxy_routes": [{
        "request_route": "host:80/jxai", "upstream_route": "other:80/api",
    }]}):
        assert not asyncio.run(app_config_proxy.has_configured_proxy_route("/jxai/apijson/manager/app-config"))
        assert not asyncio.run(app_config_proxy.has_configured_proxy_route("/jxai/apijson/example"))
    with patch.object(app_config_proxy, "get_app_config", return_value={"proxy_routes": [{
        "request_route": "host:80/public", "upstream_route": "host:80/api",
    }]}):
        assert not asyncio.run(app_config_proxy.has_configured_proxy_route("/public"))


def test_configured_proxy_is_public_but_other_routes_require_auth():
    import run
    from test.auth.request_encryption_test import KEY, encrypt_json

    with patch.dict(os.environ, {"_DB_INIT_DONE": "1"}), patch("run.preload_clients"), \
         patch("utils.cors_middleware.get_app_config", return_value={"cors_allowed_origins": []}), \
         patch("utils.response_encryption.get_app_config", return_value={"cookie_aes_key": KEY}), \
         patch("run.has_valid_api_credential", return_value=False), \
         patch("run.parse_manager_session", return_value=None), \
         patch("run.has_configured_proxy_route", side_effect=lambda path: path == "/public"), \
         patch("run.proxy_configured_request", return_value=Response(status_code=200)), \
         patch("utils.request_decryption.get_app_config", return_value={"cookie_aes_key": KEY}):
        app = run.create_app()
        client = TestClient(app)
        assert client.get("/public").status_code == 200
        assert client.get("/private").status_code == 401
        assert client.post("/jxai/apijson/manager/app-config", content=encrypt_json({}),
                           headers={"Content-Type": "application/json", "X-Request-Encrypted": "AES"}).status_code == 401


def test_proxy_forwards_path_query_method_body_and_response():
    captured = {}

    def upstream(request):
        captured["request"] = request
        return httpx.Response(
            201,
            headers=[
                ("set-cookie", "first=1"),
                ("set-cookie", "second=2"),
                ("connection", "x-internal"),
                ("x-internal", "drop"),
                ("x-upstream", "kept"),
            ],
            stream=_AsyncBody(),
        )

    transport = httpx.MockTransport(upstream)
    original_get_config = app_config_proxy.get_app_config
    original_async_client = app_config_proxy.httpx.AsyncClient
    app_config_proxy.get_app_config = lambda: {
        "proxy_routes": [{
            "request_route": "127.0.0.1:28081/zhuanfa",
            "upstream_route": "23.45.66.122:18080/zhuanfa/jsonapi",
        }]
    }
    app_config_proxy.httpx.AsyncClient = lambda **kwargs: original_async_client(
        transport=transport, **kwargs
    )

    app = FastAPI()

    @app.api_route("/{path:path}", methods=["GET", "POST"])
    async def configured_proxy(request: Request, path: str):
        return await app_config_proxy.proxy_configured_request(request, f"/{path}")

    try:
        response = TestClient(app).post(
            "/zhuanfa/orders/42?expand=true",
            content=b"payload",
            headers={"x-client": "kept", "connection": "x-private", "x-private": "drop"},
        )
    finally:
        app_config_proxy.get_app_config = original_get_config
        app_config_proxy.httpx.AsyncClient = original_async_client

    assert response.status_code == 201
    assert response.content == b"upstream response"
    assert response.headers.get_list("set-cookie") == ["first=1", "second=2"]
    assert response.headers["x-upstream"] == "kept"
    assert "x-internal" not in response.headers
    assert captured["request"].url == httpx.URL(
        "http://23.45.66.122:18080/zhuanfa/jsonapi/orders/42?expand=true"
    )
    assert captured["request"].content == b"payload"
    assert captured["request"].headers["x-client"] == "kept"
    assert captured["request"].headers["host"] == "23.45.66.122:18080"
    assert "x-private" not in captured["request"].headers


def test_proxy_does_not_match_a_partial_path_prefix():
    original_get_config = app_config_proxy.get_app_config
    app_config_proxy.get_app_config = lambda: {
        "proxy_routes": [{
            "request_route": "127.0.0.1:28081/zhuanfa",
            "upstream_route": "23.45.66.122:18080/api",
        }]
    }
    app = FastAPI()

    @app.api_route("/{path:path}", methods=["GET"])
    async def configured_proxy(request: Request, path: str):
        return await app_config_proxy.proxy_configured_request(request, f"/{path}")

    try:
        response = TestClient(app).get("/zhuanfax")
    finally:
        app_config_proxy.get_app_config = original_get_config
    assert response.status_code == 404, response.text


def test_encrypted_api_request_is_decrypted_before_proxy_forwarding():
    from utils.request_decryption import RequestDecryptionMiddleware
    from utils.response_encryption import ResponseEncryptionMiddleware
    from test.auth.request_encryption_test import KEY, encrypt_json
    import json

    captured = {}

    def upstream(request):
        captured['request'] = request
        return httpx.Response(200, stream=_AsyncBody())

    original_client = httpx.AsyncClient
    transport = httpx.MockTransport(upstream)
    app = FastAPI()
    app.add_middleware(RequestDecryptionMiddleware)
    app.add_middleware(ResponseEncryptionMiddleware)

    @app.post('/jxai/apijson/proxy/orders')
    async def proxy(request: Request):
        request.state.response_encryption_bypass = True
        return await app_config_proxy.proxy_configured_request(request, request.url.path)

    routes = {'proxy_routes': [{'request_route': 'client.example:80/jxai/apijson/proxy',
                               'upstream_route': 'upstream.example:80/api'}]}
    with patch.object(app_config_proxy, 'get_app_config', return_value=routes), \
         patch.object(app_config_proxy.httpx, 'AsyncClient', side_effect=lambda **kwargs: original_client(transport=transport, **kwargs)), \
         patch('utils.request_decryption.get_app_config', return_value={'cookie_aes_key': KEY}), \
         patch('utils.response_encryption.get_app_config', return_value={'cookie_aes_key': KEY}):
        result = TestClient(app).post('/jxai/apijson/proxy/orders', content=encrypt_json({'query': '中文'}),
                                      headers={'Content-Type': 'application/json', 'X-Request-Encrypted': 'AES'})
    assert result.content == b'upstream response'
    assert 'X-Data-Encrypted' not in result.headers
    assert json.loads(captured['request'].content) == {'query': '中文'}
    assert 'X-Request-Encrypted' not in captured['request'].headers
    assert int(captured['request'].headers['Content-Length']) == len(captured['request'].content)

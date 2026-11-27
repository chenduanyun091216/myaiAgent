from fastapi import FastAPI
from fastapi.testclient import TestClient

from models.manager import config as app_config_service
from utils import cors_middleware


def _client():
    app = FastAPI()
    app.add_middleware(cors_middleware.AppConfigCORSMiddleware)

    @app.post("/resource")
    def resource():
        return {"success": True}

    return TestClient(app)


def test_cors_origins_accept_wildcard_or_valid_origins():
    assert app_config_service._FIELDS["cors_allowed_origins"] == ["http://25.60.243.137:18181"]
    assert app_config_service._normalize_cors_allowed_origins("*") == ["*"]
    assert app_config_service._normalize_cors_allowed_origins(
        "http://25.60.243.137:18181\nhttps://app.example.com"
    ) == ["http://25.60.243.137:18181", "https://app.example.com"]


def test_cors_origins_reject_path_and_mixed_wildcard():
    for value in ("https://app.example.com/path", "*,https://app.example.com"):
        try:
            app_config_service._normalize_cors_allowed_origins(value)
        except ValueError:
            continue
        raise AssertionError(f"expected invalid CORS origin setting: {value}")


def test_cors_preflight_supports_explicit_origin_and_custom_headers():
    original_get_app_config = cors_middleware.get_app_config
    cors_middleware.get_app_config = lambda: {
        "cors_allowed_origins": ["http://25.60.243.137:18181"]
    }
    try:
        response = _client().options(
            "/resource",
            headers={
                "Origin": "http://25.60.243.137:18181",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type,jdataheader",
            },
        )
    finally:
        cors_middleware.get_app_config = original_get_app_config

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://25.60.243.137:18181"
    assert response.headers["access-control-allow-credentials"] == "true"
    assert "jdataheader" in response.headers["access-control-allow-headers"]


def test_wildcard_cors_allows_origin_without_cookie_credentials():
    original_get_app_config = cors_middleware.get_app_config
    cors_middleware.get_app_config = lambda: {"cors_allowed_origins": ["*"]}
    try:
        response = _client().options(
            "/resource",
            headers={
                "Origin": "https://any.example.com",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type,jdataheader",
            },
        )
    finally:
        cors_middleware.get_app_config = original_get_app_config

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "*"
    assert "access-control-allow-credentials" not in response.headers

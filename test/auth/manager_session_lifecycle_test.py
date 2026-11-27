import ast
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from starlette.concurrency import run_in_threadpool

from config import config
from utils.chat_embed_auth import is_chat_embed_page
from utils import manager_auth as auth
from utils.workflow_internal import workflow_internal_user
from models.manager.users import ManagerUserService


def make_app(proxy_checker=None):
    # Execute the actual middleware without application startup or live dependencies.
    tree = ast.parse(Path('run.py').read_text())
    factory = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'create_app')
    middleware = next(node for node in factory.body if isinstance(node, ast.AsyncFunctionDef) and node.name == 'cookie_auth_middleware')
    middleware.decorator_list = []
    namespace = dict(Request=Request, config=config, JSONResponse=JSONResponse, time=auth.time,
                     parse_manager_session=auth.parse_manager_session, amanager_session_status=AsyncMock(side_effect=auth.manager_session_status),
                     manager_session_error=auth.manager_session_error, renew_manager_session=auth.renew_manager_session,
                     run_in_threadpool=run_in_threadpool, has_valid_api_credential=lambda request: False,
                     call_service=__import__("utils.async_boundary", fromlist=["call_service"]).call_service,
                     has_configured_proxy_route=proxy_checker or (lambda path: False),
                     workflow_internal_user=workflow_internal_user, is_chat_embed_page=is_chat_embed_page)
    exec(compile(ast.Module(body=[middleware], type_ignores=[]), 'run.py', 'exec'), namespace)
    app = FastAPI()
    app.middleware('http')(namespace['cookie_auth_middleware'])

    @app.get('/jxai/apijson/manager/example')
    @app.get('/jxai/apijson/example')
    def example():
        hook = getattr(app.state, 'on_request', None)
        if hook:
            hook()
        return {'success': True}

    @app.get('/jxai/apijson/manager/upstream')
    def upstream():
        return JSONResponse({'error': 'upstream unauthorized'}, status_code=401)

    @app.post('/jxai/apijson/manager/logout')
    def logout():
        response = JSONResponse({'success': True})
        response.delete_cookie(config.MANAGER_COOKIE_NAME, path='/')
        return response

    return app


def test_slow_config_lookup_does_not_block_event_loop():
    import asyncio
    import httpx
    import time

    def slow_proxy_lookup(_path):
        time.sleep(0.15)
        return False

    async def exercise():
        app = make_app(slow_proxy_lookup)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            started = time.monotonic()
            request = asyncio.create_task(client.get('/jxai/apijson/example'))
            await asyncio.sleep(0.02)
            lag = time.monotonic() - started
            response = await request
        assert response.status_code == 401
        assert lag < 0.08, lag

    asyncio.run(exercise())


def test_login_issues_browser_session_cookie_and_logout_revokes_it():
    from views import manager_view

    app = FastAPI()
    app.add_api_route('/login', manager_view.manager_login, methods=['POST'])
    app.add_api_route('/logout', manager_view.manager_logout, methods=['POST'])
    user = {'username': 'alice'}
    with TestClient(app) as client, patch.object(manager_view, '_service') as factory, \
         patch.object(manager_view, 'decrypt_manager_credentials', return_value={**user, 'password': 'test'}), \
         patch.object(manager_view, '_activity_operation', return_value=False):
        service = factory.return_value
        service.aauthenticate_login = AsyncMock(return_value=(user, 'ok', None))
        service.aset_active_session = AsyncMock(return_value=True)
        service.aclear_active_session = AsyncMock()
        service.public_user.return_value = user
        response = client.post('/login', json={'credentials': {}})
        assert response.status_code == 200
        cookie = next(iter(response.cookies.jar))
        assert cookie.name == config.MANAGER_COOKIE_NAME and cookie.discard and cookie.expires is None
        claims = auth.parse_manager_session_claims(cookie.value)
        assert claims and claims[0] == 'alice'
        service.aset_active_session.assert_awaited_once_with(*claims)
        response = client.post('/logout')
        assert 'Max-Age=0' in response.headers['set-cookie']
        assert config.MANAGER_COOKIE_NAME not in client.cookies
        service.aclear_active_session.assert_awaited_once_with(*claims)


def test_activity_renews_both_cookie_and_token_without_replacing_session():
    user = {'username': 'alice', 'status': 'approved', 'active_session_id': 'original'}
    with patch.object(auth.time, 'time', return_value=10000), patch.object(config, 'MANAGER_SESSION_MAX_AGE_SECONDS', 3600), \
         patch('models.manager.users.ManagerUserService') as service:
        service.password_expired.side_effect = ManagerUserService.password_expired
        service.return_value.get_user.return_value = user
        token = auth.create_manager_session('alice', session_id='original')
        with TestClient(make_app()) as client, patch.object(auth.time, 'time', return_value=13300):
            headers = {'Cookie': f'{config.MANAGER_COOKIE_NAME}={token}', 'X-Manager-Activity': '1'}
            for path in ['/jxai/apijson/manager/example', '/jxai/apijson/example']:
                response = client.get(path, headers=headers)
                assert response.status_code == 200
                assert next(iter(response.cookies.jar)).discard
                renewed = response.cookies.get(config.MANAGER_COOKIE_NAME)
                assert auth.parse_manager_session_claims(renewed, now=16899) == ('alice', 'original')
                assert auth.parse_manager_session_claims(renewed, now=16901) is None
                assert auth.parse_manager_session_claims(token, now=13601) is None
                assert response.headers['cache-control'] == 'no-store'
            for activity in ['0', None]:
                background = {'Cookie': headers['Cookie']}
                if activity is not None:
                    background['X-Manager-Activity'] = activity
                assert 'set-cookie' not in client.get('/jxai/apijson/manager/example', headers=background).headers
            upstream = client.get('/jxai/apijson/manager/upstream', headers=headers)
            assert upstream.status_code == 401 and 'error_code' not in upstream.json()
            assert next(iter(upstream.cookies.jar)).discard
            logout = client.post('/jxai/apijson/manager/logout', headers=headers)
            assert 'Max-Age=0' in logout.headers['set-cookie']
            service.return_value.set_active_session.assert_not_called()


def test_failures_have_distinct_codes_and_never_renew():
    with patch.object(auth.time, 'time', return_value=10000), patch('models.manager.users.ManagerUserService') as service:
        service.password_expired.side_effect = ManagerUserService.password_expired
        token = auth.create_manager_session('alice', session_id='original')
        expired = auth.create_manager_session('alice', now=1, session_id='original')
        service.return_value.get_user.return_value = {'username': 'alice', 'status': 'approved', 'active_session_id': 'original'}
        with TestClient(make_app()) as client:
            for value, code in [(None, 'MANAGER_SESSION_REQUIRED'), ('坏.cookie', 'MANAGER_SESSION_INVALID'),
                                (expired, 'MANAGER_SESSION_EXPIRED')]:
                headers = {'X-Manager-Activity': '1'}
                if value:
                    # HTTP headers are ASCII; malformed Unicode is tested directly below.
                    headers['Cookie'] = f'{config.MANAGER_COOKIE_NAME}={value if value != "坏.cookie" else "bad.cookie"}'
                response = client.get('/jxai/apijson/manager/example', headers=headers)
                assert response.status_code == 401 and response.json()['error_code'] == code
                assert 'set-cookie' not in response.headers
            assert auth.manager_session_status('坏.cookie')[2] == 'MANAGER_SESSION_INVALID'
            for status, session_id, code in [('approved', 'replacement', 'MANAGER_SESSION_REPLACED'),
                                             ('disabled', 'original', 'MANAGER_ACCOUNT_UNAVAILABLE')]:
                service.return_value.get_user.return_value.update(status=status, active_session_id=session_id)
                response = client.get('/jxai/apijson/manager/example', headers={'Cookie': f'{config.MANAGER_COOKIE_NAME}={token}'})
                assert response.json()['error_code'] == code
                assert 'set-cookie' not in response.headers


def test_session_status_endpoint_is_read_only_and_uncached():
    from views.manager_view import manager_session_check
    token = auth.create_manager_session('alice', session_id='original')
    request = Request({'type': 'http', 'headers': [(b'cookie', f'{config.MANAGER_COOKIE_NAME}={token}'.encode())]})
    with patch('models.manager.users.ManagerUserService') as service:
        service.password_expired.side_effect = ManagerUserService.password_expired
        service.return_value.get_user.return_value = {'username': 'alice', 'status': 'approved', 'active_session_id': 'original'}
        response = manager_session_check(request)
        assert json.loads(response.body)['authenticated'] is True
        assert response.headers['cache-control'] == 'no-store'
        assert 'set-cookie' not in response.headers
        service.return_value.get_user.return_value['active_session_id'] = 'replacement'
        assert json.loads(manager_session_check(request).body)['error_code'] == 'MANAGER_SESSION_REPLACED'


def test_renewal_checks_replacement_at_completion_and_allows_long_active_request():
    user = {'username': 'alice', 'status': 'approved', 'active_session_id': 'original'}
    with patch.object(auth.time, 'time', return_value=10000) as clock, patch('models.manager.users.ManagerUserService') as service:
        service.password_expired.side_effect = ManagerUserService.password_expired
        service.return_value.get_user.return_value = user
        token = auth.create_manager_session('alice', session_id='original')
        app = make_app()
        with TestClient(app) as client:
            clock.return_value = 13500
            app.state.on_request = lambda: setattr(clock, 'return_value', 13700)
            headers = {'Cookie': f'{config.MANAGER_COOKIE_NAME}={token}', 'X-Manager-Activity': '1'}
            response = client.get('/jxai/apijson/manager/example', headers=headers)
            assert auth.parse_manager_session_claims(response.cookies.get(config.MANAGER_COOKIE_NAME), now=17299) == ('alice', 'original')
            clock.return_value = 13500
            app.state.on_request = lambda: user.update(active_session_id='replacement')
            assert 'set-cookie' not in client.get('/jxai/apijson/manager/example', headers=headers).headers

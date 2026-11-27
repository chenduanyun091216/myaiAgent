"""Exercise role users through the real ORM, session middleware and HTTP routes."""
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from config import config
from models.manager.entities import ManagerRole, User
from models.manager.users import ManagerUserService
from test.auth.manager_session_lifecycle_test import make_app
from test.storage.orm_support import MemoryDatabase
from utils import manager_auth
from views import manager_view, session_view


def test_role_session_preserves_admin_profile_settings_and_chat_authentication():
    database = MemoryDatabase()
    with database.storage.transaction() as session:
        session.add(ManagerRole(id=1, name='系统管理员', kind='system', menus_json='[]'))
        session.add_all([
            User(username='bdaadm', password_hash='unused', status='approved', is_admin=1,
                 role_id=1, full_name='系统管理员', organization='JXAI',
                 avatar_mode='preset', avatar_preset='portrait_02', active_session_id='active',
                 password_changed_at=datetime.now()),
            User(username='alice', password_hash='unused', status='approved', is_admin=0),
        ])

    with ExitStack() as stack:
        stack.enter_context(patch('models.manager.users.ORMClient', return_value=database))
        stack.enter_context(patch.object(ManagerUserService, 'aget_user', new=AsyncMock(
            side_effect=lambda username: ManagerUserService().get_user(username))))
        stack.enter_context(patch.object(manager_view, 'aget_app_config', return_value={
            'system_prompt': 'existing prompt', 'privacy_enabled': True, 'rag_top_k': 12,
        }))
        stack.enter_context(patch.object(manager_view, 'aget_chat_config', return_value={}))
        app = make_app()
        app.include_router(manager_view.manager_router)

        class Sessions:
            def get_user_sessions(self, username):
                assert username == 'bdaadm'
                return [{'session_id': 'existing-chat'}]

        stack.enter_context(patch.object(session_view, '_session_service', return_value=Sessions()))
        app.include_router(session_view.session_router)
        with TestClient(app) as client:
            token = manager_auth.create_manager_session('bdaadm', session_id='active')
            client.cookies.set(config.MANAGER_COOKIE_NAME, token)
            response = client.post('/jxai/apijson/manager/me', json={})
            assert response.status_code == 200
            user = response.json()['user']
            assert user['is_admin'] is True
            assert user['full_name'] == '系统管理员'
            assert user['avatar_preset'] == 'portrait_02'
            assert user['allowed_menus'] == []

            response = client.post('/jxai/apijson/manager/app-config', json={})
            assert response.status_code == 200, response.text
            assert response.json()['config']['system_prompt'] == 'existing prompt'
            response = client.post('/jxai/apijson/manager/users/query', json={})
            assert response.status_code == 200
            assert {row['username'] for row in response.json()['users']} == {'bdaadm', 'alice'}
            assert client.get('/jxai/apijson/manager/roles').status_code == 200
            response = client.post('/jxai/apijson/session/user/list', json={'name_code': 'another-user'})
            assert response.status_code == 200, response.text
            assert response.json()['sessions'][0]['session_id'] == 'existing-chat'

    database.storage.engine.dispose()


def test_complete_user_lookup_preserves_session_and_avatar_fields():
    database = MemoryDatabase()
    with database.storage.transaction() as session:
        session.add(User(username='alice', password_hash='unused', status='approved',
                         active_session_id='active', avatar_mode='preset', avatar_preset='portrait_03'))
    service = ManagerUserService()
    service.mysql_client = database
    user = service.get_user('alice')
    assert user['active_session_id'] == 'active'
    assert user['avatar_mode'] == 'preset'
    assert user['avatar_preset'] == 'portrait_03'
    database.storage.engine.dispose()


def test_role_initialization_preserves_users_and_uses_the_builtin_default():
    database = MemoryDatabase()
    service = ManagerUserService()
    service.mysql_client = database
    with database.storage.transaction() as session:
        session.add(User(username='legacy-admin', password_hash='old-hash', status='approved', is_admin=1,
                         avatar_preset='portrait_04', active_session_id='old-session'))
    service.init_user_table()
    assert service.save_role(None, '自定义角色', ['dashboard'])
    custom = next(role for role in service.list_roles() if role['name'] == '自定义角色')
    with database.storage.transaction() as session:
        session.add(User(username='legacy-regular', password_hash='old-hash', status='disabled', is_admin=0))
        session.add(User(username='assigned', password_hash='old-hash', status='approved', is_admin=0,
                         role_id=custom['id']))
    service.init_user_table()
    regular = service.get_user('legacy-regular')
    assert regular['role_name'] == '普通用户'
    assert regular['status'] == 'disabled'
    assert regular['allowed_menus'] == ['dashboard', 'chat', 'wichat', 'users']
    assert service.get_user('assigned')['role_id'] == custom['id']
    admin = service.get_user('legacy-admin')
    assert admin['is_admin'] and service.public_user(admin)['role_name'] == '管理员'
    assert admin['avatar_preset'] == 'portrait_04' and admin['active_session_id'] == 'old-session'
    assert not service.delete_user('bdaadm')
    assert not service.promote_to_admin('bdaadm')
    assert not service.set_status('bdaadm', 'disabled')
    database.storage.engine.dispose()


def test_legacy_admin_role_is_removed_on_role_initialization():
    database = MemoryDatabase()
    service = ManagerUserService()
    service.mysql_client = database
    service.init_user_table()
    assert '管理员' not in {role['name'] for role in service.list_roles()}
    with database.storage.transaction() as session:
        admin_role = ManagerRole(name='管理员', kind='admin', menus_json='[]')
        session.add(admin_role)
        session.flush()
        session.add(User(username='legacy-admin', password_hash='unused', status='approved', is_admin=0, role_id=admin_role.id))
    service.init_user_table()
    assert all(role['name'] != '管理员' for role in service.list_roles())
    migrated = service.get_user('legacy-admin')
    assert migrated['is_admin'] is True
    assert migrated['role_id'] is None
    listed = next(row for row in service.list_users() if row['username'] == 'legacy-admin')
    assert listed['role_name'] == '管理员'
    database.storage.engine.dispose()


def test_role_crud_rejects_duplicate_names_and_protects_defaults_and_assignments():
    database = MemoryDatabase()
    service = ManagerUserService()
    service.mysql_client = database
    service.init_user_table()
    roles = {role['name']: role for role in service.list_roles()}
    assert service.save_role(None, '报表查看', ['dashboard', 'users'])
    assert service.save_role(None, '数据查询', ['dashboard', 'data-distribution:query'])
    assert not service.save_role(None, '数据工坊', ['dashboard', 'data-distribution:database-workbench'])
    assert not service.save_role(None, '报表查看', ['chat'])
    assert not service.save_role(None, '缺少工作台', ['chat'])
    assert service.save_role(None, '系统配置', ['dashboard', 'system:app-config'])
    assert not service.save_role('invalid-id', '报表查看', ['chat'])
    custom = next(role for role in service.list_roles() if role['name'] == '报表查看')
    assert custom['menus'] == ['dashboard', 'users']
    assert not service.save_role(roles['系统管理员']['id'], '改名', [])
    assert not service.save_role(roles['普通用户']['id'], '改名', ['dashboard'])
    assert not service.delete_role(roles['系统管理员']['id'])
    with database.storage.transaction() as session:
        session.add(User(username='alice', password_hash='unused', status='approved', is_admin=0))
    assert service.assign_role('alice', custom['id'])
    assert service.delete_role(custom['id'])
    assert service.get_user('alice')['role_id'] == roles['普通用户']['id']
    assert not service.assign_role('bdaadm', custom['id'])
    assert service.promote_to_admin('alice')
    assert service.get_user('alice')['is_admin'] == 1
    assert service.assign_role('alice', roles['普通用户']['id'])
    assert service.get_user('alice')['is_admin'] == 0
    assert service.delete_role(roles['普通用户']['id'])
    assert service.get_user('alice')['is_admin'] == 0
    database.storage.engine.dispose()


def test_admin_role_can_be_deleted_without_promoting_assigned_users():
    database = MemoryDatabase()
    service = ManagerUserService()
    service.mysql_client = database
    service.init_user_table()
    with database.storage.transaction() as session:
        session.add(ManagerRole(name='管理员', kind='admin', menus_json='[]'))
    roles = {role['name']: role for role in service.list_roles()}
    with database.storage.transaction() as session:
        session.add(User(username='alice', password_hash='unused', status='approved', is_admin=0))
    assert service.assign_role('alice', roles['管理员']['id'])
    assert service.get_user('alice')['is_admin'] is True
    assert service.delete_role(roles['管理员']['id'])
    alice = service.get_user('alice')
    assert alice['is_admin'] is False
    assert alice['role_kind'] == 'regular'
    database.storage.engine.dispose()


def test_regular_role_http_session_is_self_only_and_cannot_manage_roles_or_settings():
    database = MemoryDatabase()
    with database.storage.transaction() as session:
        session.add(ManagerRole(id=1, name='普通用户', kind='regular', menus_json='["dashboard","chat","wichat","users"]'))
        session.add(ManagerRole(id=2, name='仅工作台', kind='regular', menus_json='["dashboard"]'))
        session.add_all([
            User(username='alice', password_hash='unused', status='approved', is_admin=0,
                 role_id=1, active_session_id='active'),
            User(username='bob', password_hash='unused', status='approved', is_admin=0,
                 role_id=2, active_session_id='bob-active'),
            User(username='admin', password_hash='unused', status='approved', is_admin=1),
        ])
    with patch('models.manager.users.ORMClient', return_value=database):
        app = make_app()
        app.include_router(manager_view.manager_router)
        with TestClient(app) as client:
            client.cookies.set(config.MANAGER_COOKIE_NAME, manager_auth.create_manager_session('alice', session_id='active'))
            me = client.post('/jxai/apijson/manager/me', json={}).json()['user']
            assert me['is_admin'] is False
            assert me['allowed_menus'] == ['dashboard', 'chat', 'wichat', 'users']
            response = client.post('/jxai/apijson/manager/users/query', json={})
            assert [row['username'] for row in response.json()['users']] == ['alice']
            assert client.get('/jxai/apijson/manager/roles').status_code == 403
            assert client.post('/jxai/apijson/manager/roles', json={'name': 'forbidden', 'menus': ['users']}).status_code == 403
            assert client.post('/jxai/apijson/manager/app-config', json={}).status_code == 403
            client.cookies.set(config.MANAGER_COOKIE_NAME, manager_auth.create_manager_session('bob', session_id='bob-active'))
            assert client.post('/jxai/apijson/manager/users/query', json={}).status_code == 403
    database.storage.engine.dispose()


def test_admin_role_http_api_rejects_duplicates_and_reassigns_on_role_deletion():
    database = MemoryDatabase()
    with database.storage.transaction() as session:
        session.add(ManagerRole(id=1, name='管理员', kind='admin', menus_json='[]'))
        session.add(User(username='role-admin', password_hash='unused', status='approved', is_admin=0,
                         role_id=1, active_session_id='active'))
        session.add(User(username='alice', password_hash='unused', status='approved', is_admin=0))
    with patch('models.manager.users.ORMClient', return_value=database):
        app = make_app()
        app.include_router(manager_view.manager_router)
        with TestClient(app) as client:
            client.cookies.set(config.MANAGER_COOKIE_NAME, manager_auth.create_manager_session('role-admin', session_id='active'))
            assert client.post('/jxai/apijson/manager/me', json={}).json()['user']['is_admin'] is True
            payload = {'name': '报表角色', 'menus': ['dashboard', 'users']}
            assert client.post('/jxai/apijson/manager/roles', json=payload).status_code == 200
            assert client.post('/jxai/apijson/manager/roles', json=payload).status_code == 400
            roles = client.get('/jxai/apijson/manager/roles').json()['roles']
            role_id = next(role['id'] for role in roles if role['name'] == '报表角色')
            assert client.put('/jxai/apijson/manager/users/alice/role', json={'role_id': role_id}).status_code == 200
            payload.update(id=role_id, menus=['dashboard', 'chat', 'users'])
            assert client.post('/jxai/apijson/manager/roles', json=payload).status_code == 200
            assert ManagerUserService().get_user('alice')['allowed_menus'] == ['dashboard', 'chat', 'users']
            assert client.delete(f'/jxai/apijson/manager/roles/{role_id}').status_code == 200
            deleted_role_user = ManagerUserService().get_user('alice')
            assert deleted_role_user['role_id'] is None
            assert deleted_role_user['allowed_menus'] == ['dashboard', 'chat', 'wichat', 'users']
    database.storage.engine.dispose()


def test_role_session_still_enforces_password_expiration():
    database = MemoryDatabase()
    with database.storage.transaction() as session:
        session.add(User(username='bdaadm', password_hash='unused', status='approved', is_admin=1,
                         active_session_id='active',
                         password_changed_at=datetime.now(UTC).replace(tzinfo=None) - timedelta(days=91)))
    with patch('models.manager.users.ORMClient', return_value=database):
        app = make_app()
        app.include_router(manager_view.manager_router)
        with TestClient(app) as client:
            client.cookies.set(config.MANAGER_COOKIE_NAME, manager_auth.create_manager_session('bdaadm', session_id='active'))
            response = client.get('/jxai/apijson/example')
            assert response.status_code == 403
            assert response.json()['error_code'] == 'PASSWORD_EXPIRED'
            assert client.post('/jxai/apijson/manager/me', json={}).json()['user']['password_expired'] is True
    database.storage.engine.dispose()


def test_role_api_documents_and_enforces_the_encrypted_json_contract():
    from test.auth.request_encryption_test import encrypt_json
    from utils.openapi_docs import install_openapi_details
    from utils.request_decryption import RequestDecryptionMiddleware

    database = MemoryDatabase()
    with database.storage.transaction() as session:
        session.add(User(username='bdaadm', password_hash='unused', status='approved', is_admin=1,
                         active_session_id='active'))
    with patch('models.manager.users.ORMClient', return_value=database):
        app = make_app()
        app.include_router(manager_view.manager_router)
        install_openapi_details(app)
        app.add_middleware(RequestDecryptionMiddleware, application=app)
        schema = app.openapi()
        assert schema['paths']['/jxai/apijson/manager/roles/query']['post']['tags'] == ['认证与用户']
        assert 'get' not in schema['paths']['/jxai/apijson/manager/roles']
        with TestClient(app) as client:
            token = manager_auth.create_manager_session('bdaadm', session_id='active')
            client.cookies.set(config.MANAGER_COOKIE_NAME, token)
            for path in ['/jxai/apijson/manager/roles', '/jxai/apijson/manager/roles/query']:
                response = client.post(path, content='{}', headers={'Content-Type': 'text/plain'})
                assert response.status_code == 415
                assert client.post(path, json={}).status_code == 400
            key = manager_auth.manager_session_crypto_key(token)
            headers = {'Content-Type': 'application/json', 'X-Request-Encrypted': 'AES', 'X-Manager-Crypto': 'session-v1'}
            response = client.post('/jxai/apijson/manager/roles', content=encrypt_json({'name': '传输测试角色', 'menus': ['dashboard', 'users']}, key), headers=headers)
            assert response.status_code == 200, response.text
            response = client.post('/jxai/apijson/manager/roles/query', content=encrypt_json({}, key), headers=headers)
            assert response.status_code == 200, response.text
            assert response.json()['roles'][0]['name'] == '传输测试角色'
    database.storage.engine.dispose()


def test_profile_and_role_save_together_and_reject_invalid_or_unprivileged_changes():
    database = MemoryDatabase()
    with database.storage.transaction() as session:
        session.add_all([ManagerRole(id=1, name='普通用户', kind='regular', menus_json='[]'),
                         ManagerRole(id=2, name='报表用户', kind='regular', menus_json='["dashboard"]'),
                         ManagerRole(id=3, name='管理员', kind='admin', menus_json='[]'),
                         ManagerRole(id=4, name='系统管理员', kind='system', menus_json='[]')])
        session.add_all([User(username='bdaadm', password_hash='unused', status='approved', is_admin=1, active_session_id='active'),
                         User(username='alice', full_name='原姓名', password_hash='unused', status='approved', is_admin=0, role_id=1, active_session_id='active')])
    with patch('models.manager.users.ORMClient', return_value=database):
        service = ManagerUserService()
        app = make_app()
        app.include_router(manager_view.manager_router)
        with TestClient(app) as client:
            client.cookies.set(config.MANAGER_COOKIE_NAME, manager_auth.create_manager_session('bdaadm', session_id='active'))
            response = client.put('/jxai/apijson/manager/users/alice', json={'full_name': '新姓名', 'role_id': 2})
            assert response.status_code == 200, response.text
            assert service.get_user('alice')['full_name'] == '新姓名'
            assert service.get_user('alice')['role_id'] == 2
            for role_id in (999, 4, None, True):
                response = client.put('/jxai/apijson/manager/users/alice', json={'full_name': '不应保存', 'role_id': role_id})
                assert response.status_code >= 400
                assert service.get_user('alice')['full_name'] == '新姓名'
                assert service.get_user('alice')['role_id'] == 2
            response = client.put('/jxai/apijson/manager/users/alice', json={'full_name': '升管理员', 'role_id': 3})
            assert response.status_code == 200, response.text
            assert service.get_user('alice')['is_admin'] == 1
            assert service.get_user('alice')['role_id'] == 3
            response = client.put('/jxai/apijson/manager/users/alice', json={'full_name': '降普通用户', 'role_id': 2})
            assert response.status_code == 200, response.text
            assert service.get_user('alice')['is_admin'] == 0
            assert service.get_user('alice')['role_id'] == 2
            client.cookies.set(config.MANAGER_COOKIE_NAME, manager_auth.create_manager_session('alice', session_id='active'))
            assert client.put('/jxai/apijson/manager/users/alice', json={'full_name': '不应保存', 'role_id': 1}).status_code == 403
            assert service.get_user('alice')['full_name'] == '降普通用户'
    database.storage.engine.dispose()

from test.storage.statements import record_statement
import bcrypt

from models.manager.users import ManagerUserService


def test_registered_and_admin_created_users_use_initial_avatar_mode():
    class Database:
        def __init__(self):
            self.sql = []

        def execute_query(self, *_args):
            return [{'id': 3}]

        def execute_update(self, query, params):
            query, params = record_statement(query, params)
            self.sql.append((query, params))
            return 1

    service = ManagerUserService()
    database = Database()
    service.mysql_client = database
    service.get_user = lambda _username: None
    service._insert_new_user = database.execute_update

    pending, error = service.register("alice", "secret1", "Alice", "Org", "Apply")
    assert error is None and pending["status"] == "pending"
    assert "'pending', 0, 3, 'default', ''" in database.sql[-1][0]

    created, error = service.create_user("bob", "secret2", "鲍勃", "Org", "Added")
    query, params = database.sql[-1]
    assert error is None and created["status"] == "approved"
    assert "'approved', 0, 3, 'default', '', CURRENT_TIMESTAMP" in query
    assert params[0] == "bob"
    assert bcrypt.checkpw(b"secret2", params[1].encode("ascii"))


def test_admin_created_user_uses_selected_assignable_role_and_rejects_system_role():
    from models.manager.entities import ManagerRole
    from test.storage.orm_support import MemoryDatabase

    database = MemoryDatabase()
    with database.storage.transaction() as session:
        session.add_all([
            ManagerRole(id=1, name='系统管理员', kind='system', menus_json='[]'),
            ManagerRole(id=2, name='普通用户', kind='regular', menus_json='["dashboard"]'),
            ManagerRole(id=3, name='管理员', kind='admin', menus_json='[]'),
        ])
    service = ManagerUserService()
    service.mysql_client = database

    created, error = service.create_user('selected', 'secret2', role_id=3)
    assert error is None
    selected = service.get_user('selected')
    assert selected['role_id'] == 3
    assert selected['role_kind'] == 'admin'
    assert selected['is_admin'] is True

    rejected, error = service.create_user('system-role', 'secret2', role_id=1)
    assert rejected is None
    assert error == '角色无效'


def test_list_users_filters_by_username_or_full_name_and_status_and_returns_avatar_fields():
    from models.manager.entities import User
    from test.storage.orm_support import MemoryDatabase
    database = MemoryDatabase()
    with database.storage.transaction() as session:
        session.add_all([
            User(username='alice', full_name='Alice', password_hash='hash', status='disabled'),
            User(username='other', full_name='Alice Other', password_hash='hash', status='disabled'),
            User(username='enabled', full_name='Alice Enabled', password_hash='hash', status='approved'),
            User(username='unrelated', full_name='Bob', password_hash='hash', status='disabled'),
        ])
    service = ManagerUserService()
    service.mysql_client = database
    rows = service.list_users('alice', 'disabled')
    assert {row['username'] for row in rows} == {'alice', 'other'}
    assert all('avatar_mode' in row for row in rows)
    assert all('password_hash' not in row for row in rows)


def test_delete_user_only_deletes_non_admin_accounts():
    from models.manager.entities import User
    from test.storage.orm_support import MemoryDatabase

    database = MemoryDatabase()
    with database.storage.transaction() as session:
        session.add_all([
            User(username='alice', password_hash='hash', status='approved'),
            User(username='admin', password_hash='hash', status='approved', is_admin=1),
        ])
    service = ManagerUserService(database)
    assert service.delete_user('alice') is True
    assert service.get_user('alice') is None
    assert service.delete_user('admin') is False
    assert service.get_user('admin') is not None
    assert service.delete_user('bdaadm') is False


def test_promote_to_admin_approves_user_and_sets_admin_flag():
    class Database:
        def execute_query(self, *_args):
            return [{'id': 2}]

        def execute_update(self, query, params):
            self.query, self.params = record_statement(query, params)
            return 1

    service = ManagerUserService()
    service.mysql_client = Database()

    assert service.promote_to_admin("alice") is True
    assert "is_admin = 1" in service.mysql_client.query
    assert "status = 'approved'" in service.mysql_client.query
    assert "WHERE username = %s AND is_admin = 0" in service.mysql_client.query
    assert service.mysql_client.params == ("alice",)


def test_demote_from_admin_preserves_system_administrator():
    class Database:
        def execute_query(self, *_args):
            return [{'id': 3}]

        def execute_update(self, query, params):
            self.query, self.params = record_statement(query, params)
            return 1

    service = ManagerUserService()
    service.mysql_client = Database()

    assert service.demote_from_admin("alice") is True
    assert "is_admin = 0" in service.mysql_client.query
    assert "WHERE username = %s AND is_admin = 1 AND username != 'bdaadm'" in service.mysql_client.query
    assert service.mysql_client.params == ("alice",)

    service.mysql_client.execute_update = lambda *_args: 0
    assert service.demote_from_admin("bdaadm") is False


def test_password_update_preserves_profile_fields_omitted_from_request():
    class Database:
        def __init__(self):
            self.sql = None

        def execute_update(self, query, params=None):
            self.sql = record_statement(query, params)
            self.binds = query.compile().params
            return 1

    service = ManagerUserService()
    service.mysql_client = Database()

    assert service.update_user("alice", None, None, None, "new-password") is True
    query, params = service.mysql_client.sql
    assert "full_name" not in query
    assert "organization" not in query
    assert "application_reason" not in query
    assert "password_hash" in query
    assert "alice" in service.mysql_client.binds.values()
    assert bcrypt.checkpw(b"new-password", service.mysql_client.binds["password_hash"].encode("ascii"))


def test_public_user_includes_custom_role_menus_but_admin_roles_keep_full_access():
    regular = ManagerUserService.public_user({
        'username': 'alice', 'full_name': 'Alice', 'status': 'approved', 'is_admin': 0,
        'role_id': 4, 'role_name': '数据查看', 'allowed_menus': ['dashboard', 'common-tools'],
    })
    assert regular['role_name'] == '数据查看'
    assert regular['allowed_menus'] == ['dashboard', 'common-tools']

    admin = ManagerUserService.public_user({
        'username': 'bdaadm', 'status': 'approved', 'is_admin': 1,
        'role_id': 1, 'role_name': '系统管理员', 'allowed_menus': ['chat'],
    })
    assert admin['role_name'] == '系统管理员'
    assert admin['allowed_menus'] == []

    role_admin = ManagerUserService.public_user({
        'username': 'alice', 'status': 'approved', 'is_admin': 0,
        'role_id': 2, 'role_kind': 'admin', 'role_name': '管理员', 'allowed_menus': ['chat'],
    })
    assert role_admin['is_admin'] is True
    assert role_admin['role_name'] == '管理员'
    assert role_admin['allowed_menus'] == []


def test_get_user_grants_admin_access_from_role_kind():
    class Database:
        def execute_query(self, _query, _params):
            return [{
                'username': 'alice', 'is_admin': 0, 'role_kind': 'admin',
                'menus_json': '["chat"]',
            }]

    service = ManagerUserService()
    service.mysql_client = Database()

    user = service.get_user('alice')

    assert user['is_admin'] is True
    assert user['allowed_menus'] == ['chat']


def _role_database():
    """Role-only disposable database so service rules run without the full schema."""
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool
    from client.orm_client import ORMClient
    from models.manager.entities import ManagerRole
    from models.storage.database import BusinessDatabase

    engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread': False})
    ManagerRole.__table__.create(engine)
    database = ORMClient(BusinessDatabase(engine))
    return database


def test_role_menu_keys_cover_every_permission_offered_by_the_role_editor():
    import re
    from models.manager.users import ROLE_MENU_KEYS

    editor = open('static/manager/users/roles.js', encoding='utf-8').read()
    block = editor.split('const managerRolePermissionGroups=', 1)[1].split('];', 1)[0]
    editor_keys = set(re.findall(r"\['([a-z0-9:\-]+)',", block))
    assert 'knowledge-base' in editor_keys
    assert editor_keys <= set(ROLE_MENU_KEYS), sorted(editor_keys - set(ROLE_MENU_KEYS))

    database = _role_database()
    service = ManagerUserService()
    service.mysql_client = database
    for key in sorted(editor_keys):
        assert service.save_role(None, f'角色-{key}', ['dashboard', key]), key
    database.storage.engine.dispose()


def test_save_role_reports_specific_reasons_and_treats_unchanged_updates_as_saved():
    from models.manager.entities import ManagerRole

    database = _role_database()
    service = ManagerUserService()
    service.mysql_client = database
    with database.storage.transaction() as session:
        session.add_all([
            ManagerRole(id=1, name='系统管理员', kind='system', menus_json='[]'),
            ManagerRole(id=2, name='普通用户', kind='regular', menus_json='["dashboard"]'),
            ManagerRole(id=3, name='报表角色', kind='regular', menus_json='["dashboard","knowledge-base"]'),
        ])

    assert service.save_role_detail(3, '报表角色', ['dashboard', 'knowledge-base']) == (True, None)
    assert service.save_role_detail(None, '报表角色', ['dashboard'])[1] == '角色名称已存在，请换一个名称'
    assert service.save_role_detail(2, '改名角色', ['dashboard'])[1] == '默认角色“普通用户”不可改名'
    assert service.save_role_detail(1, '改名角色', ['dashboard'])[1] == '系统管理员角色不可修改'
    assert service.save_role_detail(999, '报表角色', ['dashboard'])[1] == '角色不存在或已被删除，请刷新角色列表后重试'
    assert service.save_role_detail(3, '报表角色', ['dashboard', 'not-a-menu'])[1] == '菜单配置无效，请刷新页面后重试'
    assert service.save_role_detail(3, '报表角色', ['chat'])[1] == '菜单配置无效，请刷新页面后重试'
    assert service.save_role_detail('3', '报表角色', ['dashboard'])[1] == '角色 ID 无效，请刷新角色列表后重新选择'
    assert service.save_role_detail(None, '长' * 65, ['dashboard'])[1] == '角色名称不能为空，且不能超过 64 个字符'

    # MySQL reports changed rows, so an unchanged configuration returns 0 while the row still exists.
    original_update = database.execute_update
    database.execute_update = lambda statement, params=None: 0
    assert service.save_role_detail(3, '报表角色', ['dashboard', 'knowledge-base']) == (True, None)
    database.execute_update = original_update
    assert service.save_role(2, '普通用户', ['dashboard', 'chat'])
    database.storage.engine.dispose()

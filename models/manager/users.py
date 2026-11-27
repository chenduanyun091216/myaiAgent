from models.manager.entities import CollectionOwner
from models.manager.permissions import normalize_permissions
from models.manager.entities import User, UserActivity, ManagerRole, AbaoUserProfile, AbaoNotification
from models.manager.user_extend import employee_details, validate_details
from models.wichat.abao import ABAO_USERNAME, ABAO_NAME, is_abao_username
from models.wichat.account import detach_account
from models.wichat.sync import lock_sync_clock, notify
import logging
from datetime import UTC, datetime, timedelta
from math import ceil
from models.wichat.avatar import random_avatar_preset

import bcrypt
from utils.async_boundary import run_sync_complete

from client.orm_client import ORMClient, AsyncORMClient
from models.storage.database import schema_initialization_lock, get_async_database


from sqlalchemy import select, insert, update, delete, func, and_, or_, case, bindparam


CollectionOwner_table = CollectionOwner.__table__

User_table = User.__table__
Role_table = ManagerRole.__table__
AbaoUserProfile_table = AbaoUserProfile.__table__

logger = logging.getLogger(__name__)

# Menus a role may grant. Keep in sync with the manager role editor; legacy keys stay
# accepted so stored role definitions keep saving after the navigation was split into
# finer-grained permissions.
ROLE_MENU_KEYS = (
    'dashboard', 'chat', 'wichat', 'workflow', 'agent-studio', 'template', 'knowledge-base', 'vector', 'files', 'help',
    'data:query',
    'data:integration', 'data:import',
    'data:scheduler', 'data:sql2api',
    'common-tools:aes',
    'common-tools:json', 'common-tools:compare', 'common-tools:python',
    'tools:docs', 'tools:custom', 'tools:call',
    'system:app-config', 'system:runtime-logs', 'system:announcements', 'system:user-list', 'system:roles',
    'users', 'common-tools', 'tools',
)


def _utc_now():
    return datetime.now(UTC).replace(tzinfo=None)


class ManagerUserService:
    """管理用户、注册申请和管理员审批。"""

    def __init__(self, mysql_client=None):
        self._mysql_client = mysql_client

    @property
    def mysql_client(self):
        if self._mysql_client is None:
            self._mysql_client = ORMClient()
        return self._mysql_client

    @mysql_client.setter
    def mysql_client(self, value):
        self._mysql_client = value

    @staticmethod
    def _hash_password(password):
        return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("ascii")

    @staticmethod
    def _matches_password(password, password_hash):
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))

    def init_user_table(self):
        if not self.mysql_client.ensure_table_exists(User, UserActivity, ManagerRole, AbaoUserProfile, AbaoNotification):
            raise RuntimeError("初始化业务表失败")
        # create_all does not add indexes to existing tables; nullable historical dates stay distinct.
        with schema_initialization_lock(self.mysql_client.storage.engine):
            for index in UserActivity.__table__.indexes:
                if index.name == 'uq_user_activity_daily':
                    index.create(self.mysql_client.storage.engine, checkfirst=True)
        self.mysql_client.execute_update(
            update(User_table).where(User_table.c.password_changed_at.is_(None)).values(password_changed_at=_utc_now())
        )
        if self.mysql_client.last_error:
            raise RuntimeError('初始化密码到期时间失败') from self.mysql_client.last_error
        # 管理员权限属于账号状态，不再初始化可删除的“管理员”角色。
        defaults = (
            ('系统管理员', 'system', '[]'),
            ('普通用户', 'regular', '["dashboard","chat","wichat","users"]'),
        )
        with self.mysql_client.transaction():
            for name, kind, menus_json in defaults:
                if not self.mysql_client.insert_missing(ManagerRole, {'name': name, 'kind': kind, 'menus_json': menus_json}):
                    raise RuntimeError(f'初始化默认角色失败: {self.mysql_client.last_error}')
            legacy_admin_roles = self.mysql_client.execute_query(
                select(Role_table.c.id).where(Role_table.c.kind == 'admin')
            ) or []
            legacy_admin_role_ids = [role['id'] for role in legacy_admin_roles]
            if legacy_admin_role_ids:
                self.mysql_client.execute_update(
                    update(User_table).where(User_table.c.role_id.in_(legacy_admin_role_ids)).values(role_id=None, is_admin=1)
                )
                self.mysql_client.execute_update(delete(Role_table).where(Role_table.c.kind == 'admin'))
            default_names = {kind: name for name, kind, _ in defaults}
            role_ids = {role['kind']: role['id'] for role in self.list_roles() if default_names.get(role['kind']) == role['name']}
            if len(role_ids) != len(defaults):
                raise RuntimeError('默认角色类型不一致，无法迁移用户角色')
            self.mysql_client.execute_update(update(User_table).where(User_table.c.role_id == role_ids['system']).values(is_admin=1))
            self.mysql_client.execute_update(update(User_table).where(and_(User_table.c.is_admin == 0, User_table.c.role_id.is_(None))).values(role_id=role_ids['regular']))

    def create_first_admin(self, username, password):
        """Called only by the local initializer under the installation lock."""
        import re
        from models.manager.password_policy import validate_password

        if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}', username) or is_abao_username(username):
            raise ValueError('用户名须以字母开头，最多 64 个字符，仅允许字母、数字和下划线')
        if error := validate_password(password, username):
            raise ValueError(error)
        with self.mysql_client.storage.transaction() as session:
            role = session.scalar(select(ManagerRole).where(ManagerRole.kind == 'system').with_for_update())
            if role is None:
                raise RuntimeError('系统管理员角色尚未初始化')
            if session.scalar(select(User.id).where(User.role_id == role.id).limit(1)) is not None:
                return False
            if session.scalar(select(User.id).where(User.username == username)) is not None:
                raise ValueError('用户名已存在，请选择其他用户名')
            session.add(User(username=username, password_hash=self._hash_password(password),
                             password_changed_at=_utc_now(), full_name='系统管理员',
                             status='approved', is_admin=1, role_id=role.id, approved_at=_utc_now()))
        return True

    def list_roles(self):
        import json
        rows = self.mysql_client.execute_query(select(Role_table).order_by(Role_table.c.id)) or []
        for row in rows:
            try:
                row['menus'] = normalize_permissions(json.loads(row.get('menus_json') or '[]'))
            except (TypeError, ValueError):
                row['menus'] = []
        return rows

    def save_role(self, role_id, name, menus):
        saved, _error = self.save_role_detail(role_id, name, menus)
        return saved

    def save_role_detail(self, role_id, name, menus):
        """Create or update a regular role and return ``(saved, user-facing error)``.

        The error is specific so the manager UI can tell a duplicate name from a
        protected default role or an invalid menu payload.
        """
        import json
        default_role_name = '普通用户'
        if role_id is not None and (type(role_id) is not int or role_id <= 0):
            return False, '角色 ID 无效，请刷新角色列表后重新选择'
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 64:
            return False, '角色名称不能为空，且不能超过 64 个字符'
        if not isinstance(menus, list) or 'dashboard' not in menus or any(not isinstance(menu, str) or menu not in ROLE_MENU_KEYS for menu in menus):
            return False, '菜单配置无效，请刷新页面后重试'
        clean_name = name.strip()
        values = {'name': clean_name, 'menus_json': json.dumps(list(dict.fromkeys(menus)), ensure_ascii=False)}
        role = None
        if role_id:
            rows = self.mysql_client.execute_query(
                select(Role_table.c.id, Role_table.c.kind, Role_table.c.name).where(Role_table.c.id == role_id), ()
            ) or []
            if not rows:
                return False, '角色不存在或已被删除，请刷新角色列表后重试'
            role = rows[0]
            if role.get('kind') == 'system':
                return False, '系统管理员角色不可修改'
            if role.get('kind') != 'regular':
                return False, '管理员角色拥有全部菜单权限，不支持在此修改'
            if role.get('name') == default_role_name and clean_name != default_role_name:
                return False, f'默认角色“{default_role_name}”不可改名'
        same_name = self.mysql_client.execute_query(
            select(Role_table.c.id).where(Role_table.c.name == clean_name), ()
        ) or []
        if any(row.get('id') != role_id for row in same_name):
            return False, '角色名称已存在，请换一个名称'
        if role:
            affected = self.mysql_client.execute_update(
                update(Role_table).where(and_(Role_table.c.id == role_id, Role_table.c.kind == 'regular', or_(Role_table.c.name != default_role_name, Role_table.c.name == clean_name))).values(**values)
            )
            if affected is None:
                return False, '保存角色失败，请稍后重试'
            if affected == 0:
                # MySQL reports changed rows: an unchanged configuration matches the row but updates nothing.
                still_exists = self.mysql_client.execute_query(
                    select(Role_table.c.id).where(Role_table.c.id == role_id), ()
                ) or []
                if not still_exists:
                    return False, '角色不存在或已被删除，请刷新角色列表后重试'
            return True, None
        affected = self.mysql_client.execute_update(insert(Role_table).values(**values, kind='regular'))
        if affected is None or affected == 0:
            raced = self.mysql_client.execute_query(select(Role_table.c.id).where(Role_table.c.name == clean_name), ()) or []
            return False, '角色名称已存在，请换一个名称' if raced else '保存角色失败，请稍后重试'
        return True, None

    def delete_role(self, role_id):
        with self.mysql_client.transaction():
            role = self.mysql_client.execute_query(select(Role_table.c.id, Role_table.c.kind).where(Role_table.c.id == role_id).with_for_update())
            if not role:
                return False
            if role[0]['kind'] == 'system':
                return False
            fallback = self.mysql_client.execute_query(select(Role_table.c.id).where(and_(Role_table.c.kind == 'regular', Role_table.c.id != role_id)).order_by(Role_table.c.id).limit(1)) or []
            self.mysql_client.execute_update(update(User_table).where(User_table.c.role_id == role_id).values(role_id=fallback[0]['id'] if fallback else None, is_admin=0))
            return self.mysql_client.execute_update(delete(Role_table).where(and_(Role_table.c.id == role_id, Role_table.c.kind != 'system'))) > 0

    def assign_role(self, username, role_id):
        if type(role_id) is not int or role_id <= 0 or is_abao_username(username):
            return False
        with self.mysql_client.transaction():
            role = self.mysql_client.execute_query(select(Role_table.c.id, Role_table.c.kind).where(Role_table.c.id == role_id).with_for_update()) or []
            if not role or role[0]['kind'] == 'system':
                return False
            target = self.get_user(username)
            if not target or target.get('role_kind') == 'system':
                return False
            return self.mysql_client.execute_update(update(User_table).where(User_table.c.username == username).values(role_id=role_id, is_admin=int(role[0]['kind'] == 'admin'))) > 0

    def default_role_id(self):
        rows = self.mysql_client.execute_query(select(Role_table.c.id).where(and_(Role_table.c.kind == 'regular', Role_table.c.name == '普通用户')).limit(1)) or []
        if not rows:
            rows = self.mysql_client.execute_query(select(Role_table.c.id).where(Role_table.c.kind == 'regular').order_by(Role_table.c.id).limit(1)) or []
        return rows[0]['id'] if rows else None

    def init_collection_owner_table(self):
        if not self.mysql_client.ensure_table_exists(CollectionOwner):
            raise RuntimeError("初始化业务表失败")

    def get_collection_owner(self, collection_name):
        rows = self.mysql_client.execute_query(
            select(CollectionOwner_table.c.owner_username).select_from(CollectionOwner_table).where((CollectionOwner_table.c.collection_name == bindparam('p0'))).limit(1),
            (collection_name,),
        ) or []
        return rows[0].get("owner_username") if rows else None

    def ensure_collection_owner(self, collection_name, owner_username="__system__"):
        self.mysql_client.insert_missing(CollectionOwner, {'collection_name': collection_name, 'owner_username': owner_username})
        return self.get_collection_owner(collection_name)

    def ensure_collection_owners(self, collection_names, owner_username="__system__"):
        names = list(dict.fromkeys(name for name in collection_names if name))
        if not names:
            return {}

        def read(names_to_read):
            return self.mysql_client.execute_query(
                select(CollectionOwner_table.c.collection_name, CollectionOwner_table.c.owner_username)
                .select_from(CollectionOwner_table)
                .where(CollectionOwner_table.c.collection_name.in_(names_to_read)),
            ) or []

        rows = read(names)
        owners = {row['collection_name']: row['owner_username'] for row in rows}
        missing = [name for name in names if name not in owners]
        if missing:
            with self.mysql_client.transaction():
                for name in missing:
                    self.mysql_client.insert_missing(
                        CollectionOwner, {'collection_name': name, 'owner_username': owner_username},
                    )
            owners.update({row['collection_name']: row['owner_username'] for row in read(missing)})
        return {name: owners.get(name) or owner_username for name in names}

    def set_collection_owner(self, collection_name, owner_username):
        with self.mysql_client.transaction():
            self.mysql_client.insert_missing(CollectionOwner, {'collection_name': collection_name, 'owner_username': owner_username})
            return self.mysql_client.execute_update(
                update(CollectionOwner_table).where(
                    CollectionOwner_table.c.collection_name == collection_name,
                ).values(
                    owner_username=owner_username,
                ),
            )

    def delete_collection_owner(self, collection_name):
        return self.mysql_client.execute_update(
            delete(CollectionOwner_table).where((CollectionOwner_table.c.collection_name == bindparam('p0'))), (collection_name,)
        )

    @staticmethod
    def _user_statement():
        return select(User_table, Role_table.c.name.label('role_name'), Role_table.c.kind.label('role_kind'), Role_table.c.menus_json).select_from(User_table.outerjoin(Role_table, User_table.c.role_id == Role_table.c.id)).where((User_table.c.username == bindparam('p0'))).limit(1)

    @staticmethod
    def _user_result(rows):
        import json
        if rows:
            rows[0]['is_admin'] = bool(rows[0].get('is_admin') or rows[0].get('role_kind') in {'system', 'admin'})
            try:
                rows[0]['allowed_menus'] = normalize_permissions(json.loads(rows[0].get('menus_json') or ('[]' if rows[0].get('role_kind') else '["dashboard","chat","wichat","users"]')))
            except (TypeError, ValueError):
                rows[0]['allowed_menus'] = []
        return rows[0] if rows else None

    def get_user(self, username):
        return self._user_result(self.mysql_client.execute_query(self._user_statement(), (username,)))

    async def aget_user(self, username):
        client = AsyncORMClient(get_async_database())
        return self._user_result(await client.execute_query(self._user_statement(), (username,)))

    def set_active_session(self, username, session_id):
        if is_abao_username(username):
            return False
        return self.mysql_client.execute_update(
            update(User_table).values(active_session_id=bindparam('p0')).where(and_((User_table.c.username == bindparam('p1')), (User_table.c.status == 'approved'))),
            (session_id, username),
        )

    def clear_active_session(self, username, session_id):
        return self.mysql_client.execute_update(
            update(User_table).values(active_session_id=None).where(and_((User_table.c.username == bindparam('p0')), (User_table.c.active_session_id == bindparam('p1')))),
            (username, session_id),
        )

    async def aset_active_session(self, username, session_id):
        if is_abao_username(username):
            return False
        try:
            return await AsyncORMClient(get_async_database()).execute_update(
                update(User_table).values(active_session_id=bindparam('p0')).where(and_((User_table.c.username == bindparam('p1')), (User_table.c.status == 'approved'))),
                (session_id, username),
            )
        except Exception:
            logger.warning('写入登录状态失败')
            return 0

    async def aclear_active_session(self, username, session_id):
        try:
            return await AsyncORMClient(get_async_database()).execute_update(
                update(User_table).values(active_session_id=None).where(and_((User_table.c.username == bindparam('p0')), (User_table.c.active_session_id == bindparam('p1')))),
                (username, session_id),
            )
        except Exception:
            logger.warning('清除登录状态失败')
            return 0

    def authenticate(self, username, password):
        if is_abao_username(username):
            return None
        user = self.get_user(username)
        if not user or user["status"] != "approved" or not self._matches_password(password, user["password_hash"]):
            return None
        return user

    @staticmethod
    def password_expired(user, now=None):
        changed = user.get('password_changed_at')
        return bool(changed and (now or _utc_now()) >= changed + timedelta(days=90))

    @staticmethod
    def password_days_remaining(user, now=None):
        changed = user.get('password_changed_at')
        return max(0, ceil(((changed + timedelta(days=90)) - (now or _utc_now())).total_seconds() / 86400)) if changed else 90

    def authenticate_login(self, username, password, now=None):
        if is_abao_username(username):
            return None, 'invalid', None
        now = now or _utc_now()
        with self.mysql_client.storage.transaction() as session:
            user = session.execute(select(User).where(User.username == username).with_for_update()).scalar_one_or_none()
            if user is None:
                return None, 'invalid', None
            if user.status != 'approved':
                return None, user.status, None
            if user.login_blocked_until and now < user.login_blocked_until:
                return None, 'paused', user.login_blocked_until
            if not bcrypt.checkpw(password.encode('utf-8'), user.password_hash.encode('utf-8')):
                user.failed_password_attempts = (user.failed_password_attempts or 0) + 1
                limit = 5
                if user.failed_password_attempts >= limit:
                    user.status = 'disabled'
                    user.login_blocked_until = None
                    return None, 'disabled', None
                if user.failed_password_attempts == 3:
                    user.login_blocked_until = now + timedelta(minutes=10)
                    return None, 'paused', user.login_blocked_until
                return None, 'invalid', None
            user.failed_password_attempts = 0
            user.login_blocked_until = None
            result = {column.name: getattr(user, column.name) for column in User_table.c}
        role_rows = self.mysql_client.execute_query(select(Role_table.c.name, Role_table.c.kind, Role_table.c.menus_json).where(Role_table.c.id == result.get('role_id')).limit(1)) or []
        if role_rows:
            import json
            result['role_name'] = role_rows[0]['name']
            result['role_kind'] = role_rows[0]['kind']
            result['is_admin'] = bool(result.get('is_admin') or role_rows[0]['kind'] in {'system', 'admin'})
            try:
                result['allowed_menus'] = normalize_permissions(json.loads(role_rows[0]['menus_json'] or '[]'))
            except (TypeError, ValueError):
                result['allowed_menus'] = []
        return result, 'ok', None
    async def aauthenticate_login(self, username, password, now=None):
        if is_abao_username(username):
            return (None, 'invalid', None)
        database = get_async_database()
        client = AsyncORMClient(database)
        now = now or _utc_now()
        async with database.transaction() as session:
            user = (await session.execute(select(User).where(User.username == username).with_for_update())).scalar_one_or_none()
            if user is None:
                return (None, 'invalid', None)
            if user.status != 'approved':
                return (None, user.status, None)
            if user.login_blocked_until and now < user.login_blocked_until:
                return (None, 'paused', user.login_blocked_until)
            if not await run_sync_complete(bcrypt.checkpw, password.encode('utf-8'), user.password_hash.encode('utf-8')):
                user.failed_password_attempts = (user.failed_password_attempts or 0) + 1
                limit = 5
                if user.failed_password_attempts >= limit:
                    user.status = 'disabled'
                    user.login_blocked_until = None
                    return (None, 'disabled', None)
                if user.failed_password_attempts == 3:
                    user.login_blocked_until = now + timedelta(minutes=10)
                    return (None, 'paused', user.login_blocked_until)
                return (None, 'invalid', None)
            user.failed_password_attempts = 0
            user.login_blocked_until = None
            result = {column.name: getattr(user, column.name) for column in User_table.c}
        role_rows = await client.execute_query(select(Role_table.c.name, Role_table.c.kind, Role_table.c.menus_json).where(Role_table.c.id == result.get('role_id')).limit(1)) or []
        if role_rows:
            import json
            result['role_name'] = role_rows[0]['name']
            result['role_kind'] = role_rows[0]['kind']
            result['is_admin'] = bool(result.get('is_admin') or role_rows[0]['kind'] in {'system', 'admin'})
            try:
                result['allowed_menus'] = normalize_permissions(json.loads(role_rows[0]['menus_json'] or '[]'))
            except (TypeError, ValueError):
                result['allowed_menus'] = []
        return (result, 'ok', None)

    def _insert_new_user(self, statement, params):
        with self.mysql_client.transaction():
            session = self.mysql_client._local.session
            lock_sync_clock(session)
            if session.scalar(select(User.id).where(User.username == params[0])):
                return False
            recipients = detach_account(session, params[0])
            inserted = self.mysql_client.execute_update(statement, params)
        notify(recipients)
        return inserted

    def register(self, username, password, full_name="", organization="", application_reason=""):
        if is_abao_username(username) or str(full_name or "").strip() == ABAO_NAME:
            return None, "A宝为系统保留名称，不可使用"
        if self.get_user(username):
            return None, "用户名已存在"
        password_hash = self._hash_password(password)
        inserted = self._insert_new_user(
            insert(User_table).values(username=bindparam('p0'), password_hash=bindparam('p1'), password_changed_at=_utc_now(), full_name=bindparam('p2'), organization=bindparam('p3'), application_reason=bindparam('p4'), status='pending', is_admin=0, role_id=self.default_role_id(), avatar_mode='default', avatar_preset=''),
            (username, password_hash, full_name, organization, application_reason),
        )
        if not inserted:
            return None, "注册失败"
        return {"username": username, "status": "pending"}, None

    def create_user(self, username, password, full_name="", organization="", application_reason="", role_id=None):
        if is_abao_username(username) or str(full_name or "").strip() == ABAO_NAME:
            return None, "A宝为系统保留名称，不可使用"
        if self.get_user(username):
            return None, "用户名已存在"
        if role_id is not None:
            if type(role_id) is not int or role_id <= 0:
                return None, "角色无效"
            roles = self.mysql_client.execute_query(
                select(Role_table.c.id, Role_table.c.kind).where(Role_table.c.id == role_id).limit(1)
            ) or []
            if not roles or roles[0].get('kind') not in {'admin', 'regular'}:
                return None, "角色无效"
        password_hash = self._hash_password(password)
        if role_id is None:
            query = insert(User_table).values(username=bindparam('p0'), password_hash=bindparam('p1'), password_changed_at=_utc_now(), full_name=bindparam('p2'), organization=bindparam('p3'), application_reason=bindparam('p4'), status='approved', is_admin=0, role_id=self.default_role_id(), avatar_mode='default', avatar_preset='', approved_at=func.current_timestamp())
            params = (username, password_hash, full_name, organization, application_reason)
        else:
            query = insert(User_table).values(username=bindparam('p0'), password_hash=bindparam('p1'), password_changed_at=_utc_now(), full_name=bindparam('p2'), organization=bindparam('p3'), application_reason=bindparam('p4'), status='approved', is_admin=int(roles[0]['kind'] == 'admin'), role_id=bindparam('p5'), avatar_mode='default', avatar_preset='', approved_at=func.current_timestamp())
            params = (username, password_hash, full_name, organization, application_reason, role_id)
        inserted = self._insert_new_user(query, params)
        if not inserted:
            return None, "用户创建失败"
        return {"username": username, "status": "approved"}, None

    def list_display_users(self):
        return self.mysql_client.execute_query(
            select(User_table.c.username, User_table.c.full_name).where(User_table.c.username != ABAO_USERNAME).order_by(User_table.c.username)
        ) or []

    def list_users(self, search=None, status=None):
        statement = select(*(column for column in User_table.c if column.name not in {'password_hash', 'password_changed_at', 'failed_password_attempts', 'login_blocked_until', 'active_session_id', 'updated_at'})).where(User_table.c.username != ABAO_USERNAME)
        if search:
            statement = statement.where(or_(User_table.c.username.like(f"%{search}%"), User_table.c.full_name.like(f"%{search}%")))
        if status:
            statement = statement.where(User_table.c.status == status)
        rows = self.mysql_client.execute_query(statement.order_by(User_table.c.is_admin.desc(), User_table.c.created_at.desc())) or []
        if rows:
            profiles = self.mysql_client.execute_query(
                select(AbaoUserProfile_table.c.username, AbaoUserProfile_table.c.profile, AbaoUserProfile_table.c.style)
                .where(AbaoUserProfile_table.c.username.in_([row['username'] for row in rows]))
            ) or []
            profile_by_user = {row['username']: row for row in profiles}
        else:
            profile_by_user = {}
        roles = {role['id']: role for role in self.list_roles()}
        for row in rows:
            assistant_profile = profile_by_user.get(row['username'], {})
            row['abao_profile'] = assistant_profile.get('profile') or ''
            row['abao_style'] = assistant_profile.get('style') or ''
            role = roles.get(row.get('role_id'), {})
            row['role_kind'] = role.get('kind')
            row['is_admin'] = bool(row.get('is_admin') or row.get('role_kind') in {'system', 'admin'})
            row['role_name'] = role.get('name') or ('管理员' if row['is_admin'] else '普通用户')
            for key in ("created_at", "approved_at"):
                if row.get(key) is not None:
                    row[key] = row[key].isoformat(sep=" ")
        return rows

    def get_abao_profile(self, username):
        rows = self.mysql_client.execute_query(
            select(AbaoUserProfile_table.c.profile, AbaoUserProfile_table.c.style)
            .where(AbaoUserProfile_table.c.username == bindparam('p0')).limit(1),
            (username,),
        ) or []
        return {'profile': rows[0].get('profile') or '', 'style': rows[0].get('style') or ''} if rows else {'profile': '', 'style': ''}

    def _save_abao_profile(self, username, profile=None, style=None, updated_by=''):
        self.mysql_client.insert_missing(AbaoUserProfile, {'username': username, 'profile': '', 'style': '', 'updated_by': ''})
        values = {'updated_by': updated_by, 'updated_at': func.current_timestamp()}
        if profile is not None:
            values['profile'] = profile
        if style is not None:
            values['style'] = style
        return self.mysql_client.execute_update(
            update(AbaoUserProfile_table).where(AbaoUserProfile_table.c.username == username).values(**values)
        ) >= 0

    def set_status(self, username, status):
        if is_abao_username(username) or status not in {"approved", "rejected", "disabled"}:
            return False
        target = User_table.c.is_admin == 0
        if status == 'approved':
            target = or_(target, User_table.c.status == 'disabled')
        affected = self.mysql_client.execute_update(
            update(User_table).values(status=bindparam('p0'), approved_at=case(((bindparam('p1') == 'approved'), func.current_timestamp()), else_=None), failed_password_attempts=0, login_blocked_until=None).where(and_((User_table.c.username == bindparam('p2')), target)),
            (status, status, username),
        )
        return affected > 0

    def promote_to_admin(self, username):
        if is_abao_username(username):
            return False
        roles = self.mysql_client.execute_query(select(Role_table.c.id).where(Role_table.c.kind == 'admin').limit(1)) or []
        affected = self.mysql_client.execute_update(
            update(User_table).values(
                is_admin=1, role_id=roles[0]['id'] if roles else None, status='approved', approved_at=func.current_timestamp(),
            ).where(and_(User_table.c.username == bindparam('p0'), User_table.c.is_admin == 0)),
            (username,),
        )
        return affected > 0

    def demote_from_admin(self, username):
        if is_abao_username(username):
            return False
        regular_role_id = self.default_role_id()
        system_roles = select(Role_table.c.id).where(Role_table.c.kind == 'system')
        affected = self.mysql_client.execute_update(
            update(User_table).values(is_admin=0, role_id=regular_role_id).where(and_(
                User_table.c.username == bindparam('p0'),
                User_table.c.is_admin == 1,
                or_(User_table.c.role_id.is_(None), User_table.c.role_id.not_in(system_roles)),
            )),
            (username,),
        )
        return affected > 0

    def delete_user(self, username):
        if is_abao_username(username):
            return False
        with self.mysql_client.transaction():
            session = self.mysql_client._local.session
            lock_sync_clock(session)
            username = session.scalar(select(User.username).where(User.username == username, User.is_admin == 0))
            if username is None:
                return False
            affected = self.mysql_client.execute_update(
                delete(User_table).where(User_table.c.username == username, User_table.c.is_admin == 0),
            )
            if not affected:
                return False
            recipients = detach_account(session, username, deleting=True)
            self.mysql_client.execute_update(delete(AbaoUserProfile).where(AbaoUserProfile.username == username))
            self.mysql_client.execute_update(delete(AbaoNotification).where(AbaoNotification.username == username))
        notify(recipients)
        return True

    def get_employee_details(self, username):
        with self.mysql_client.transaction():
            return employee_details(self.mysql_client._local.session, username)

    def update_user_with_employee_details(self, username, full_name, organization, application_reason,
                                          password, details, actor, expected_user_id, **options):
        values = validate_details(details)
        with self.mysql_client.transaction():
            session = self.mysql_client._local.session
            if not self.update_user(username, full_name, organization, application_reason, password, **options):
                raise ValueError('无法修改该用户')
            if employee_details(session, username, values, actor, expected_user_id=expected_user_id) is None:
                raise ValueError('账号已变更，请刷新用户列表')
        return True

    def update_user(self, username, full_name, organization, application_reason, password=None, role_id=None,
                    abao_profile=None, abao_style=None, updated_by=''):
        if is_abao_username(username):
            return False
        for value in (abao_profile, abao_style):
            if value is not None and (not isinstance(value, str) or len(value.strip()) > 1000):
                return False
        values = {
            key: str(value or "").strip()
            for key, value in (
                ("full_name", full_name),
                ("organization", organization),
                ("application_reason", application_reason),
            )
            if value is not None
        }
        if password:
            values['password_hash'] = self._hash_password(str(password))
            values['password_changed_at'] = _utc_now()
            values['failed_password_attempts'] = 0
            values['login_blocked_until'] = None
        if role_id is not None:
            if type(role_id) is not int or role_id <= 0:
                return False
            with self.mysql_client.transaction():
                roles = self.mysql_client.execute_query(select(Role_table.c.id, Role_table.c.kind).where(Role_table.c.id == role_id).with_for_update()) or []
                if not roles or roles[0]['kind'] == 'system':
                    return False
                target = self.get_user(username)
                if not target or target.get('role_kind') == 'system':
                    return False
                values['role_id'] = role_id
                values['is_admin'] = int(roles[0]['kind'] == 'admin')
                changed = self.mysql_client.execute_update(update(User_table).where(User_table.c.username == username).values(**values)) if values else 0
                profile_requested = abao_profile is not None or abao_style is not None
                if profile_requested and not self._save_abao_profile(username, abao_profile, abao_style, updated_by):
                    return False
                return changed > 0 or profile_requested
        profile_requested = abao_profile is not None or abao_style is not None
        if not values and not profile_requested:
            return False
        if profile_requested:
            with self.mysql_client.transaction():
                if not self.get_user(username):
                    return False
                if values:
                    self.mysql_client.execute_update(update(User_table).where(User_table.c.username == username).values(**values))
                return self._save_abao_profile(username, abao_profile, abao_style, updated_by)
        return self.mysql_client.execute_update(update(User_table).where(User_table.c.username == username).values(**values)) > 0

    @staticmethod
    def public_user(user):
        if not user:
            return None
        return {
            "username": user["username"],
            "full_name": user.get("full_name") or "",
            "organization": user.get("organization") or "",
            "application_reason": user.get("application_reason") or "",
            "status": user["status"],
            "is_admin": bool(user.get("is_admin") or user.get("role_kind") in {"system", "admin"}),
            "role_id": user.get("role_id"),
            "role_kind": user.get("role_kind"),
            "role_name": "系统管理员" if user.get("role_kind") == "system" else "管理员" if user.get("is_admin") or user.get("role_kind") == "admin" else user.get('role_name') or "普通用户",
            "allowed_menus": [] if user.get("is_admin") or user.get("role_kind") in {"system", "admin"} else user.get('allowed_menus', ["dashboard", "chat", "wichat", "users"]),
            "password_expired": ManagerUserService.password_expired(user),
            "password_days_remaining": ManagerUserService.password_days_remaining(user),
            "avatar_mode": user.get("avatar_mode") or "default",
            "avatar_preset": user.get("avatar_preset") or "",
            "avatar_file_id": user.get("avatar_file_id") or None,
        }

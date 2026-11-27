from unittest import TestCase
from unittest.mock import AsyncMock, patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from models.manager.activity import ManagerActivityService
from test.storage.orm_support import MemoryDatabase


class UserActivityTest(TestCase):
    def setUp(self):
        self.service = ManagerActivityService()
        self.service.database = MemoryDatabase()
        from models.manager.entities import User
        with self.service.database.storage.transaction() as session:
            session.add_all([User(id=10, username='alice', password_hash='test'), User(id=11, username='bob', password_hash='test')])
        self.user = {'id': 10, 'username': 'alice', 'status': 'approved', 'is_admin': 0}

    def test_records_pagination_and_account_isolation(self):
        self.assertTrue(self.service.record(self.user, 'login'))
        from sqlalchemy import insert
        from models.manager.activity import activity_now
        from models.manager.entities import UserActivity
        for _ in range(22):
            self.service.database.execute_update(insert(UserActivity).values(user_id=10, username='alice', event_type='module', module='workflow', created_at=activity_now()))
        self.service.record({**self.user, 'id': 11}, 'login')
        first = self.service.query(10)
        second = self.service.query(10, 2)
        self.assertEqual(first['total'], 23)
        self.assertEqual(len(first['records']), 20)
        self.assertEqual(len(second['records']), 3)
        self.assertEqual(second['records'][-1]['event_type'], 'login')
        self.assertEqual(first['records'][0]['module_name'], '工作流')
        self.assertEqual(self.service.query(99)['records'], [])
        self.assertEqual(self.service.query(11)['total'], 1)

    def test_wichat_and_function_tabs_are_recorded(self):
        from models.manager.activity import MODULES
        modules = ['wichat'] + [name for name in MODULES if ':' in name]
        self.assertEqual(len(modules), 11)
        for module in modules:
            self.assertLessEqual(len(module), 32)
            self.assertTrue(self.service.record(self.user, 'module', module))
            self.assertTrue(self.service.record(self.user, 'module', module))
            rows = self.service.query(10, module=module)['records']
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]['visit_count'], 2)
            self.assertEqual(rows[0]['module_name'], MODULES[module])

    def test_invalid_modules_and_failed_write(self):
        with self.assertRaises(ValueError):
            self.service.record(self.user, 'module', 'unknown')
        self.service.database.fail_insert = True
        self.assertFalse(self.service.record(self.user, 'login'))
        self.assertFalse(self.service.record(self.user, 'module', 'workflow'))
        self.service.database.fail_insert = False
        self.assertTrue(self.service.record(self.user, 'module', 'workflow'))
        self.assertEqual(self.service.query(10)['total'], 1)

    def test_prior_login_detects_history_before_today(self):
        from datetime import timedelta
        from sqlalchemy import insert
        from models.manager.activity import activity_now
        from models.manager.entities import UserActivity
        self.assertFalse(self.service.has_prior_login(10))
        self.assertFalse(self.service.has_prior_login(11))
        self.service.database.execute_update(insert(UserActivity).values(
            user_id=10, username='alice', event_type='login', created_at=activity_now() - timedelta(days=1)))
        self.assertTrue(self.service.has_prior_login(10))
        self.assertFalse(self.service.has_prior_login(11))

    def test_usage_counts_aggregate_top_level_modules(self):
        self.assertEqual(self.service.usage_counts(10), {})
        self.service.record(self.user, 'module', 'data-distribution:query')
        self.service.record(self.user, 'module', 'data-distribution:sql2api')
        self.service.record(self.user, 'module', 'help')
        counts = self.service.usage_counts(10)
        self.assertEqual(counts.get('data-distribution'), 2)
        self.assertEqual(counts.get('help'), 1)
        self.assertEqual(self.service.usage_counts(11), {})

    def test_api_permissions_and_validation(self):
        from views import manager_view as view
        app = FastAPI()
        app.include_router(view.manager_router)
        client = TestClient(app)
        with patch.object(view, '_current_user', return_value=self.user), patch.object(view, 'ManagerActivityService', return_value=self.service):
            self.assertEqual(client.post('/jxai/apijson/manager/user-activity/query', json={'username':'bob'}).status_code, 403)
            self.assertEqual(client.post('/jxai/apijson/manager/user-activity/query', json={'page':True}).status_code, 400)
            self.assertEqual(client.post('/jxai/apijson/manager/user-activity/record', json={'module':'unknown'}).status_code, 400)
            self.assertEqual(client.post('/jxai/apijson/manager/user-activity/record', json={'module':'workflow', 'username':'bob', 'client_ip':'203.0.113.5'}).status_code, 200)
            self.assertIsNone(self.service.query(10)['records'][0]['client_ip'])
            result = client.post('/jxai/apijson/manager/user-activity/query', json={}).json()
            self.assertEqual(result['records'][0]['username'], 'alice')
        with patch.object(view, '_current_user', return_value=None):
            self.assertEqual(client.post('/jxai/apijson/manager/user-activity/query', json={}).status_code, 401)

    def test_login_records_only_after_session_saved(self):
        from views import manager_view as view
        from unittest.mock import MagicMock
        app = FastAPI()
        app.include_router(view.manager_router)
        client = TestClient(app, client=('198.51.100.27', 12345), headers={'X-Forwarded-For':'203.0.113.99'})
        users = MagicMock()
        users.authenticate_login.return_value = ({**self.user, 'allowed_menus': ['wichat']}, 'ok', None)
        users.public_user.return_value = {'username': 'alice'}
        users.set_active_session.return_value = True
        users.aauthenticate_login = AsyncMock(side_effect=users.authenticate_login)
        users.aset_active_session = AsyncMock(side_effect=users.set_active_session)
        with patch.object(view, '_service', return_value=users), patch.object(view, 'decrypt_manager_credentials', return_value={'username':'alice', 'password':'test-only'}), patch.object(view, 'ManagerActivityService', return_value=self.service), patch('models.wichat.proactive.send_abao_login_notice') as notice:
            self.assertEqual(client.post('/jxai/apijson/manager/login', json={'credentials':{}}).status_code, 200)
            self.assertEqual(self.service.query(10)['records'][0]['event_type'], 'login')
            self.assertEqual(self.service.query(10)['records'][0]['client_ip'], '198.51.100.27')
            notice.assert_awaited_once()
            users.set_active_session.return_value = False
            self.assertEqual(client.post('/jxai/apijson/manager/login', json={'credentials':{}}).status_code, 500)
            self.assertEqual(self.service.query(10)['total'], 1)

    def test_combined_filters_all_users_and_date_boundaries(self):
        from datetime import datetime
        from sqlalchemy import insert
        from models.manager.entities import UserActivity
        for uid, module, stamp in [(10, 'workflow', '2026-10-18 23:59:59'), (10, 'workflow', '2026-10-19 00:00:00'), (11, 'workflow', '2026-10-19 23:59:59'), (11, 'chat', '2026-10-19 12:00:00'), (10, 'workflow', '2026-10-20 00:00:00')]:
            self.service.database.execute_update(insert(UserActivity).values(user_id=uid, username=str(uid), event_type='module', module=module, created_at=datetime.fromisoformat(stamp)))
        result = self.service.query(None, module='workflow', start_date='2026-10-19', end_date='2026-10-19')
        self.assertEqual(result['total'], 2)
        self.assertEqual([r['user_id'] for r in result['records']], [11, 10])
        self.assertEqual(self.service.query(10, module='workflow', start_date='2026-10-19', end_date='2026-10-19')['total'], 1)
        self.assertEqual(self.service.query(None, module='login')['total'], 0)

    def test_filter_api_admin_all_users_and_validation(self):
        from views import manager_view as view
        from unittest.mock import MagicMock
        app = FastAPI()
        app.include_router(view.manager_router)
        client = TestClient(app)
        users = MagicMock()
        users.list_display_users.return_value = [{'username':'alice','full_name':'Alice'}]
        self.service.record(self.user, 'login')
        self.service.record({**self.user, 'id':11, 'username':'bob'}, 'module', 'chat')
        with patch.object(view, '_current_user', return_value={**self.user, 'is_admin':1}), patch.object(view, '_service', return_value=users), patch.object(view, 'ManagerActivityService', return_value=self.service):
            result = client.post('/jxai/apijson/manager/user-activity/query', json={'username':''}).json()
            self.assertEqual(result['total'], 2)
            self.assertEqual(len(result['users']), 1)
            result = client.post('/jxai/apijson/manager/user-activity/query', json={'username':'', 'module':'login'}).json()
            self.assertEqual(result['total'], 1)
            for payload in [{'module':'bad'}, {'start_date':'2026-10-20','end_date':'2026-10-19'}, {'start_date':'2026-02-30'}, {'end_date':123}]:
                self.assertEqual(client.post('/jxai/apijson/manager/user-activity/query', json=payload).status_code, 400)
        with patch.object(view, '_current_user', return_value=self.user), patch.object(view, 'ManagerActivityService', return_value=self.service):
            self.assertEqual(client.post('/jxai/apijson/manager/user-activity/query', json={'username':''}).status_code, 403)
            result = client.post('/jxai/apijson/manager/user-activity/query', json={}).json()
            self.assertEqual(result['total'], 1)
            self.assertEqual([u['username'] for u in result['users']], ['alice'])

    def test_module_visits_are_counted_daily(self):
        from datetime import datetime
        with patch('models.manager.activity.activity_now', return_value=datetime(2026, 10, 19, 9)):
            for _ in range(100):
                self.assertTrue(self.service.record(self.user, 'module', 'workflow'))
        rows = self.service.query(10)['records']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['visit_count'], 100)
        self.assertIsNone(rows[0]['client_ip'])
        with patch('models.manager.activity.activity_now', return_value=datetime(2026, 10, 20, 1)):
            self.service.record(self.user, 'module', 'workflow')
        self.assertEqual(self.service.query(10)['total'], 2)
        self.service.record(self.user, 'module', 'chat')
        self.service.record({**self.user, 'id': 11}, 'module', 'workflow')
        self.assertEqual(self.service.query(11)['records'][0]['visit_count'], 1)
        self.service.record(self.user, 'login')
        self.service.record(self.user, 'login')
        self.assertEqual(self.service.query(10, module='login')['total'], 2)

    def test_existing_schema_columns_are_added_without_rewriting_history(self):
        from sqlalchemy import create_engine, text, MetaData
        from models.manager.entities import UserActivity
        from models.storage.schema_columns import ensure_missing_columns
        engine = create_engine('sqlite://')
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE jxai_user_activity (id INTEGER PRIMARY KEY, user_id BIGINT NOT NULL, username VARCHAR(64) NOT NULL, event_type VARCHAR(16) NOT NULL, module VARCHAR(32) NOT NULL, created_at DATETIME NOT NULL)"))
            connection.execute(text("INSERT INTO jxai_user_activity VALUES (1, 10, 'alice', 'module', 'workflow', '2026-10-18 09:00:00')"))
        metadata = MetaData()
        table = UserActivity.__table__.to_metadata(metadata)
        ensure_missing_columns(engine, metadata)
        for index in table.indexes:
            index.create(engine, checkfirst=True)
        with engine.connect() as connection:
            row = connection.execute(table.select()).mappings().one()
            self.assertEqual(row['visit_count'], 1)
            self.assertIsNone(row['activity_date'])
            self.assertIsNone(row['last_visited_at'])
            self.assertIsNone(row['client_ip'])
        engine.dispose()

    def test_activity_names_follow_user_id_and_deleted_history_remains(self):
        from sqlalchemy import update, delete
        from models.manager.entities import User
        self.service.record(self.user, 'module', 'workflow')
        self.service.database.execute_update(update(User).where(User.id == 10).values(full_name='张三'))
        self.assertEqual(self.service.query(10)['records'][0]['full_name'], '张三')
        self.service.database.execute_update(delete(User).where(User.id == 10))
        result = self.service.query(None)
        self.assertEqual(result['total'], 1)
        self.assertIsNone(result['records'][0]['full_name'])

    def test_successful_login_reports_only_the_first_login_of_each_day(self):
        from datetime import datetime
        with patch('models.manager.activity.activity_now', return_value=datetime(2026, 11, 4, 9)):
            self.assertTrue(self.service.record_login_and_check_daily(self.user))
            self.assertFalse(self.service.record_login_and_check_daily(self.user))
        with patch('models.manager.activity.activity_now', return_value=datetime(2026, 11, 5, 9)):
            self.assertTrue(self.service.record_login_and_check_daily(self.user))
        self.assertEqual(self.service.query(10, module='login')['total'], 3)

    def test_activity_service_returns_all_modules_ever_used(self):
        self.service.record(self.user, 'module', 'workflow')
        self.service.record(self.user, 'module', 'chat')
        self.service.record(self.user, 'module', 'workflow')
        self.assertEqual(self.service.used_modules(10), {'workflow', 'chat'})

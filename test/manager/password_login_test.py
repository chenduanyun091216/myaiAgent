import bcrypt
import asyncio
import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from models.manager.entities import User
from models.manager.users import ManagerUserService
from test.storage.orm_support import MemoryDatabase


class PasswordLoginTest(unittest.TestCase):
    def setUp(self):
        self.service = ManagerUserService()
        self.service.mysql_client = MemoryDatabase()
        with self.service.mysql_client.storage.transaction() as session:
            for name in ('alice', 'bdaadm'):
                session.add(User(username=name, password_hash=bcrypt.hashpw(b'Good!River82', bcrypt.gensalt()).decode(), status='approved', is_admin=int(name == 'bdaadm')))
        self.now = datetime(2026, 10, 22, 12, 0)

    def test_regular_user_pause_then_disable(self):
        for _ in range(2):
            self.assertEqual(self.service.authenticate_login('alice', 'wrong', self.now)[1], 'invalid')
        self.assertEqual(self.service.authenticate_login('alice', 'wrong', self.now)[1], 'paused')
        self.assertEqual(self.service.authenticate_login('alice', 'Good!River82', self.now + timedelta(minutes=1))[1], 'paused')
        self.assertEqual(self.service.authenticate_login('alice', 'wrong', self.now + timedelta(minutes=10))[1], 'invalid')
        self.assertEqual(self.service.authenticate_login('alice', 'wrong', self.now + timedelta(minutes=10))[1], 'disabled')
        self.assertEqual(self.service.get_user('alice')['status'], 'disabled')
        self.service.set_status('alice', 'approved')
        self.assertEqual(self.service.authenticate_login('alice', 'Good!River82', self.now + timedelta(minutes=11))[1], 'ok')

    def test_system_admin_disabled_at_three_failures(self):
        for _ in range(2):
            self.assertEqual(self.service.authenticate_login('bdaadm', 'wrong', self.now)[1], 'invalid')
        self.assertEqual(self.service.authenticate_login('bdaadm', 'wrong', self.now)[1], 'disabled')
        self.assertEqual(self.service.get_user('bdaadm')['status'], 'disabled')
        self.assertFalse(self.service.set_status('bdaadm', 'approved'))

    def test_other_admin_can_be_restored(self):
        self.service.promote_to_admin('alice')
        for _ in range(2):
            self.service.authenticate_login('alice', 'wrong', self.now)
        self.service.authenticate_login('alice', 'wrong', self.now)
        self.service.authenticate_login('alice', 'wrong', self.now + timedelta(minutes=10))
        self.service.authenticate_login('alice', 'wrong', self.now + timedelta(minutes=10))
        self.assertEqual(self.service.get_user('alice')['status'], 'disabled')
        self.assertTrue(self.service.set_status('alice', 'approved'))
        self.assertEqual(self.service.get_user('alice')['failed_password_attempts'], 0)

    def test_success_clears_failures_and_password_age(self):
        self.service.authenticate_login('alice', 'wrong', self.now)
        self.assertEqual(self.service.authenticate_login('alice', 'Good!River82', self.now)[1], 'ok')
        self.assertEqual(self.service.get_user('alice')['failed_password_attempts'], 0)
        self.assertTrue(self.service.password_expired({'password_changed_at': self.now - timedelta(days=90)}, self.now))
        self.assertEqual(self.service.password_days_remaining({'password_changed_at': self.now - timedelta(days=84)}, self.now), 6)

    def test_expired_session_cannot_use_business_route(self):
        from fastapi.testclient import TestClient
        from config import config
        import run

        expired = {'username': 'alice', 'status': 'approved', 'is_admin': False,
                   'password_changed_at': datetime.now(UTC).replace(tzinfo=None) - timedelta(days=91)}
        with patch.dict('os.environ', {'_DB_INIT_DONE': '1'}), patch.object(run, 'preload_clients'), patch.object(
            run, 'parse_manager_session', return_value='alice'
        ), patch.object(run, 'amanager_session_status', return_value=(expired, ('alice', 'session'), None)), patch.object(
            run, 'has_valid_api_credential', return_value=False
        ), patch.object(
            run, 'has_configured_proxy_route', return_value=False
        ), patch('utils.cors_middleware.get_app_config', return_value={'cors_allowed_origins': []}
        ):
            app = run.create_app()
            client = TestClient(app)
            client.cookies.set(config.MANAGER_COOKIE_NAME, 'signed')
            response = client.get('/jxai/manager/unknown')
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()['error_code'], 'PASSWORD_EXPIRED')

    def test_expired_user_can_change_password_but_not_only_profile(self):
        from views import manager_view

        expired = {'username': 'alice', 'status': 'approved', 'is_admin': False,
                   'password_changed_at': datetime.now(UTC).replace(tzinfo=None) - timedelta(days=91)}

        class Request:
            def __init__(self, body):
                self.body = body

            async def json(self):
                return self.body

        class Service:
            def authenticate(self, username, password):
                return username == 'alice' and password == 'old-password'

            def update_user(self, username, *_args):
                return username == 'alice'

        with patch.object(manager_view, '_current_user', return_value=expired), patch.object(manager_view, '_service', return_value=Service()):
            profile = asyncio.run(manager_view.manager_user_update(Request({'full_name': 'Alice'}), 'alice'))
            with patch.object(manager_view, 'decrypt_manager_credentials', side_effect=[
                {'username': 'alice', 'password': 'New!River82', 'password_confirm': 'New!River82'},
                {'username': 'alice', 'password': 'old-password'},
            ]):
                changed = asyncio.run(manager_view.manager_user_update(Request({'credentials': {}, 'current_credentials': {}}), 'alice'))
        self.assertEqual(profile.status_code, 403)
        self.assertEqual(changed['success'], True)

    def test_expired_cookie_cannot_bypass_gate_with_file_download(self):
        from views import file_view

        expired = {'username': 'alice', 'status': 'approved',
                   'password_changed_at': datetime.now(UTC).replace(tzinfo=None) - timedelta(days=91)}
        with patch.object(file_view, 'approved_manager_user', return_value=expired), patch.object(
            file_view, '_service', side_effect=AssertionError('expired download must not read file')
        ):
            response = asyncio.run(file_view.download_file(object(), 'a' * 32))
        self.assertEqual(response.status_code, 403)

    def test_existing_password_age_starts_once_at_upgrade(self):
        database = MemoryDatabase()
        service = ManagerUserService()
        service.mysql_client = database
        with database.storage.transaction() as session:
            session.add(User(username='legacy', password_hash='stored-hash', status='approved'))
        service.init_user_table()
        first = service.get_user('legacy')['password_changed_at']
        self.assertLess(abs((datetime.now(UTC).replace(tzinfo=None) - first).total_seconds()), 60)
        service.init_user_table()
        self.assertEqual(service.get_user('legacy')['password_changed_at'], first)


if __name__ == '__main__':
    unittest.main()

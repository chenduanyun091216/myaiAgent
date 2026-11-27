import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from models.manager.quick_access import QuickAccessService as RealQuickAccessService
from views import quick_access_view as view


class QuickAccessViewTest(unittest.TestCase):
    def setUp(self):
        self.actor = None
        self.items = []

        class Service:
            def load(inner, username, is_admin=False):
                return self.items if username == 'alice' else []

            def save(inner, username, items, is_admin=False):
                self.owner = username
                self.items = RealQuickAccessService._normalize(items, is_admin)
                return self.items

        self.patches = [
            patch.object(view, 'approved_manager_user', lambda _request: self.actor),
            patch.object(view, 'QuickAccessService', Service),
        ]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)
        app = FastAPI()
        app.include_router(view.quick_access_router)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def test_routes_require_identity_and_use_session_owner(self):
        self.assertEqual(self.client.post('/jxai/apijson/manager/quick-access/query', json={}).status_code, 401)
        self.actor = {'username': 'alice'}
        response = self.client.post('/jxai/apijson/manager/quick-access', json={
            'username': 'bob', 'items': [{'view': 'chat', 'tab': None}],
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.owner, 'alice')
        loaded = self.client.post('/jxai/apijson/manager/quick-access/query', json={})
        self.assertEqual(loaded.json()['items'][0]['view'], 'chat')
        self.assertEqual(loaded.headers['cache-control'], 'no-store')

    def test_saves_knowledge_base_shortcut(self):
        self.actor = {'username': 'alice'}
        response = self.client.post('/jxai/apijson/manager/quick-access', json={
            'items': [{'view': 'knowledge-base', 'tab': None}],
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['items'][0]['view'], 'knowledge-base')

    def test_rejects_unknown_or_duplicate_items(self):
        self.actor = {'username': 'alice'}
        for items in (
            [{'view': 'missing', 'tab': None}],
            [{'view': 'chat', 'tab': None}, {'view': 'chat'}],
        ):
            with self.subTest(items=items):
                self.assertEqual(self.client.post('/jxai/apijson/manager/quick-access', json={'items': items}).status_code, 422)


if __name__ == '__main__':
    unittest.main()

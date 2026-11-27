import json
import unittest

from models.manager.entities import QuickAccess
from models.manager.quick_access import QuickAccessError, QuickAccessService
from test.storage.orm_support import MemoryDatabase


class QuickAccessServiceTest(unittest.TestCase):
    def setUp(self):
        self.db = MemoryDatabase()
        self.service = QuickAccessService(self.db)

    def test_save_and_load_are_account_scoped_and_keep_order(self):
        items = [
            {'view': 'data-distribution', 'tab': 'import'},
            {'view': 'chat', 'tab': None},
        ]
        self.service.save('alice', items)
        self.assertEqual(self.service.load('alice'), [
            {'id': 'data-distribution:import', 'title': 'data-distribution', 'view': 'data-distribution', 'tab': 'import'},
            {'id': 'chat:', 'title': 'chat', 'view': 'chat', 'tab': None},
        ])
        self.assertEqual(self.service.load('bob'), [])
        self.service.save('alice', [])
        self.assertEqual(self.service.load('alice'), [])

    def test_rejects_unknown_duplicate_and_excess_items(self):
        for items in (
            [{'view': 'unknown', 'tab': None}],
            [{'view': 'chat'}, {'view': 'chat', 'tab': None}],
            [{'view': 'chat', 'tab': None}] * 7,
            [{'view': 'users', 'tab': None}],
            [{'view': 'database-workbench'}],
        ):
            with self.subTest(items=items), self.assertRaises(QuickAccessError):
                self.service.save('alice', items)

    def test_saves_data_query_shortcut(self):
        saved = self.service.save('alice', [{'view': 'data-distribution', 'tab': 'query'}])
        self.assertEqual(saved[0]['id'], 'data-distribution:query')
        self.assertEqual(self.service.load('alice'), saved)

    def test_legacy_document_shortcuts_load_in_order_without_rewriting_storage(self):
        self.service.init_table()
        legacy = json.dumps([{'view': 'help'}, {'view': 'chat'}, {'view': 'tools'}])
        with self.db.storage.transaction() as session:
            session.add(QuickAccess(username='alice', items_json=legacy))
        loaded = self.service.load('alice')
        self.assertEqual([(item['view'], item['tab']) for item in loaded],
                         [('tools', 'help'), ('chat', None)])
        with self.db.storage.transaction() as session:
            self.assertEqual(session.query(QuickAccess).one().items_json, legacy)
        saved = self.service.save('alice', [*loaded, {'view': 'tools', 'tab': 'custom'}])
        self.assertEqual(self.service.load('alice'), saved)

    def test_browser_migration_accepts_legacy_document_shortcuts(self):
        saved = self.service.save('alice', [{'view': 'tools'}, {'view': 'help'}])
        self.assertEqual([item['tab'] for item in saved], ['help'])

    def test_load_skips_retired_workbench_without_discarding_other_shortcuts(self):
        self.service.init_table()
        with self.db.storage.transaction() as session:
            session.add(QuickAccess(username='alice', items_json=json.dumps([
                {'view': 'chat'}, {'view': 'database-workbench'}, {'view': 'files'},
            ])))
        self.assertEqual([item['view'] for item in self.service.load('alice')], ['chat', 'files'])


if __name__ == '__main__':
    unittest.main()

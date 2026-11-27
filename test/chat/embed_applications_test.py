import unittest
from unittest.mock import patch

from models.chat.embed_applications import create_application, delete_application, load_applications, update_application


class EmbedApplicationSettingsTest(unittest.IsolatedAsyncioTestCase):
    async def test_origin_can_be_cleared_explicitly_and_is_preserved_when_omitted(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock

        from views.manager_view import manager_chat_embed_app_create, manager_chat_embed_app_update

        saved = {'apps': {}}

        async def save_setting(_key, patch_data, *, defaults, normalize):
            saved.update(normalize(saved, patch_data))

        payload = {'app_id': '110017', 'name': '业务门户', 'enabled': True}
        request = SimpleNamespace(json=AsyncMock(return_value=payload))
        with patch('views.manager_view._manager_permission', return_value=True), \
                patch('models.chat.embed_applications.save_setting', new=save_setting):
            result = await manager_chat_embed_app_create(request)
            self.assertEqual(result['app']['origin'], '')
            payload['origin'] = 'https://portal.example.com'
            result = await manager_chat_embed_app_update(request, '110017')
            self.assertEqual(result['app']['origin'], payload.pop('origin'))
            result = await manager_chat_embed_app_update(request, '110017')
            self.assertEqual(result['app']['origin'], 'https://portal.example.com')
            payload['origin'] = '*'
            self.assertEqual((await manager_chat_embed_app_update(request, '110017')).status_code, 400)
            payload['origin'] = '  '
            result = await manager_chat_embed_app_update(request, '110017')
            self.assertEqual(result['app']['origin'], '')
            self.assertEqual(saved['apps']['110017']['origin'], '')

    async def test_manager_saves_patterns_with_only_matching_business_tables(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock

        from views.manager_view import manager_chat_embed_app_create, manager_chat_embed_app_update

        saved = {'apps': {}}

        async def save_setting(_key, patch_data, *, defaults, normalize):
            saved.update(normalize(saved, patch_data))

        payload = {
            'app_id': '110017', 'name': '业务门户', 'origin': 'https://portal.example.com', 'enabled': True,
            'sql_table_scope': ['szhyg*', 'jxai*', '*orders', '*asset*'],
        }
        request = SimpleNamespace(json=AsyncMock(return_value=payload))
        tables = ['szhyg_sales', 'jxai_business', 'jxai_chat_message', 'jxai_runtime_config',
                  'jxai_user', 'vendor_orders', 'region_assets_view', 'unmatched']
        with patch('views.manager_view._manager_permission', return_value=True), \
                patch('agent.agent_toolkit.database.list_table_names', return_value=tables), \
                patch('models.chat.embed_applications.save_setting', new=save_setting):
            result = await manager_chat_embed_app_create(request)
            self.assertEqual(result['app']['sql_table_scope'], payload['sql_table_scope'])
            self.assertEqual(saved['apps']['110017']['sql_table_scope'],
                             ['szhyg_sales', 'jxai_business', 'vendor_orders', 'region_assets_view'])
            for invalid in ('*', 'missing*', 'jxai_chat_*', 'jxai_user'):
                payload['sql_table_scope'] = [invalid]
                response = await manager_chat_embed_app_update(request, '110017')
                self.assertEqual(response.status_code, 400)
            payload['sql_table_scope'] = ['jxai*']
            result = await manager_chat_embed_app_update(request, '110017')
            self.assertEqual(result['app']['sql_table_scope'], ['jxai*'])
            self.assertEqual(saved['apps']['110017']['sql_table_scope'], ['jxai_business'])

    async def test_default_chat_mode_can_be_updated_and_survives_legacy_updates(self):
        saved = {'apps': {}}

        async def save_setting(_key, patch_data, *, defaults, normalize):
            saved.update(normalize(saved, patch_data))

        fields = ('110017', '业务门户', 'https://portal.example.com', [], [])
        with patch('models.chat.embed_applications.save_setting', new=save_setting):
            app = await create_application(*fields, bool, default_chat_mode='search')
            self.assertEqual(app['default_chat_mode'], 'search')
            app = await update_application(*fields, True, bool, default_chat_mode='search_sql')
            self.assertEqual(app['default_chat_mode'], 'search_sql')
            await update_application(*fields, True, bool)
            self.assertEqual(saved['apps']['110017']['default_chat_mode'], 'search_sql')
            with self.assertRaisesRegex(ValueError, '默认对话模式'):
                await update_application(*fields, True, bool, default_chat_mode=['invalid'])

    async def test_create_stores_exact_scopes_without_application_credentials(self):
        saved = {}

        async def save_setting(_key, patch_data, *, defaults, normalize):
            saved.update(normalize(defaults, patch_data))

        with patch('models.chat.embed_applications.save_setting', new=save_setting):
            app = await create_application('110017', '业务门户', 'https://portal.example.com',
                                           ['orders', 'orders'], ['public_docs'],
                                           lambda value: value == 'https://portal.example.com')

        self.assertEqual(app['app_id'], '110017')
        self.assertEqual(app['sql_table_scope'], ['orders'])
        self.assertEqual(app['rag_collection'], ['public_docs'])
        self.assertNotIn('secret_hash', saved['apps']['110017'])
        self.assertNotIn('secret', saved['apps']['110017'])

    async def test_create_rejects_duplicate_id(self):
        async def save_setting(_key, patch_data, *, defaults, normalize):
            normalize({'apps': {'110017': {'name': 'existing'}}}, patch_data)

        with patch('models.chat.embed_applications.save_setting', new=save_setting):
            with self.assertRaisesRegex(ValueError, 'app_id 已存在'):
                await create_application('110017', '业务门户', 'https://portal.example.com',
                                         [], [], lambda _value: True)

    async def test_update_retires_old_secret_and_changes_only_app_scope(self):
        saved = {}
        previous = {'110017': {'secret_hash': 'f' * 64, 'origin': 'https://old.example.com'}}

        async def save_setting(_key, patch_data, *, defaults, normalize):
            saved.update(normalize({'apps': previous}, patch_data))

        with patch('models.chat.embed_applications.save_setting', new=save_setting):
            app = await update_application('110017', '新门户', 'https://portal.example.com',
                                           ['orders'], ['docs'], False, lambda _value: True)

        self.assertNotIn('secret_hash', app)
        self.assertFalse(app['enabled'])
        self.assertEqual(saved['apps']['110017']['sql_table_scope'], ['orders'])

    async def test_cannot_bind_chat_history_tables_or_wildcards(self):
        for table in ('jxai_chat_message', 'JXAI_CHAT_SESSION', 'jxai_chat_embed_message', 'jxai_*'):
            with self.subTest(table=table), self.assertRaisesRegex(ValueError, '具体业务表'):
                await create_application('110017', '业务门户', 'https://portal.example.com',
                                         [table], [], lambda _value: True)

    async def test_deleted_application_is_hidden_and_its_id_stays_reserved(self):
        saved = {'apps': {'110017': {'enabled': True}, '110018': {'enabled': True}}}

        async def save_setting(_key, patch_data, *, defaults, normalize):
            saved.update(normalize(saved, patch_data))

        with patch('models.chat.embed_applications.save_setting', new=save_setting), \
                patch('models.chat.embed_applications.load_setting', return_value=saved), \
                patch('models.chat.embed_applications._cache', {'loaded_at': 0, 'apps': None}):
            self.assertIn('110017', await load_applications())
            await delete_application('110017')
            self.assertEqual(await load_applications(), {'110018': {'enabled': True}})
            self.assertEqual(saved['apps']['110017'], {'deleted': True})
            with self.assertRaisesRegex(ValueError, 'app_id 已存在'):
                await create_application('110017', '业务门户', 'https://portal.example.com', [], [], bool)


if __name__ == '__main__':
    unittest.main()

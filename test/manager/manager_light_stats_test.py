import tempfile
import asyncio
import unittest
from unittest.mock import patch

from models.files.storage import FileStorageService
from test.storage.orm_support import MemoryDatabase


class LightStatsTest(unittest.TestCase):
    def test_overview_keeps_visibility_and_skips_listing_and_filter_scans(self):
        with tempfile.TemporaryDirectory() as directory:
            database = MemoryDatabase()
            service = FileStorageService(database, directory)
            service.save_bytes(b'one', 'one.txt', 'text/plain', created_by='one')
            service.save_bytes(b'two!', 'two.txt', 'text/plain', created_by='two')
            database.queries.clear()
            expected = service.storage_stats('one', False)
            full_query_count = len(database.queries)
            database.queries.clear()
            with patch.object(service, 'list_files', side_effect=AssertionError('must not read list')), patch.object(service, '_filter_option_counts', side_effect=AssertionError('must not scan filters')):
                result = service.overview_stats('one', False)
            self.assertEqual(len(database.queries), 2)
            self.assertGreater(full_query_count, 2)
            self.assertEqual(result, {key: expected[key] for key in ('total', 'total_bytes', 'group_count')})
            self.assertEqual(result['total'], 1)
            self.assertEqual(service.overview_stats('two', False)['total_bytes'], 4)
            self.assertEqual(service.overview_stats('one', True)['total'], 2)

    def test_light_api_options_preserve_existing_responses_and_auth(self):
        from unittest.mock import Mock
        from views import manager_view, file_view
        service = Mock()
        service.count_templates.return_value = 5
        service.list_templates.return_value = [{'identifier':'legacy'}]
        with patch.object(manager_view, '_logged_in_user', return_value={'username':'one'}), patch.object(manager_view, 'AsyncPromptTemplateReader', return_value=service):
            self.assertEqual(asyncio.run(manager_view.manager_templates(None, {'count_only':True})), {'success':True,'count':5})
            service.list_templates.assert_not_called()
            self.assertEqual(asyncio.run(manager_view.manager_templates(None, {}))['templates'], [{'identifier':'legacy'}])
        with patch.object(manager_view, '_logged_in_user', return_value=None):
            self.assertEqual(asyncio.run(manager_view.manager_templates(None, {'count_only':True})).status_code, 401)
        service.overview_stats.return_value = {'total':2,'total_bytes':7,'group_count':0}
        with patch.object(file_view, '_current_user', return_value={'username':'one','is_admin':False}), patch.object(file_view, '_service', return_value=service):
            result = asyncio.run(file_view.file_stats(None, {'summary_only':True}))
            self.assertEqual(result['total'], 2)
            service.overview_stats.assert_called_once_with('one', False)
            service.storage_stats.assert_not_called()

    def test_overview_counts_empty_owned_groups_and_shared_files(self):
        with tempfile.TemporaryDirectory() as directory:
            service = FileStorageService(MemoryDatabase(), directory)
            service.create_group('empty one', 'one')
            service.create_group('empty two', 'two')
            item = service.save_bytes(b'shared', 'shared.txt', 'text/plain', created_by='two')
            service.update_common_download(item['file_id'], True, 'admin', True)
            for username, admin in [('one',False),('two',False),('admin',True)]:
                expected = service.storage_stats(username, admin)
                self.assertEqual(service.overview_stats(username, admin), {key:expected[key] for key in ('total','total_bytes','group_count')})

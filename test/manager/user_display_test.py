import asyncio
from unittest.mock import patch
from views import manager_view
from models.manager.users import ManagerUserService
from test.storage.orm_support import MemoryDatabase


def test_display_directory_contains_only_public_identity_fields():
    service = ManagerUserService()
    service.mysql_client = MemoryDatabase()
    service.create_user('qsz', 'test-only-password', full_name='丘石珍', organization='private test')
    rows = service.list_display_users()
    assert rows == [{'username': 'qsz', 'full_name': '丘石珍'}]
    assert all(set(row) == {'username', 'full_name'} for row in rows)
    with patch.object(manager_view, '_logged_in_user', return_value=None):
        assert asyncio.run(manager_view.manager_user_display_names(object())).status_code == 401
    with patch.object(manager_view, '_logged_in_user', return_value={'username': 'qsz'}), patch.object(manager_view, '_service', return_value=service):
        assert asyncio.run(manager_view.manager_user_display_names(object())) == {'success': True, 'users': rows}


def test_file_creator_filter_is_forwarded_without_changing_viewer():
    from views import file_view
    class Request:
        pass
    with patch.object(file_view, '_current_user', return_value={'username': 'viewer', 'is_admin': False}), patch.object(file_view, '_service') as service:
        service.return_value.storage_stats.return_value = {'files': [], 'total': 0}
        result = asyncio.run(file_view.list_files(Request(), {'created_by': 'qsz', 'limit': 1, 'offset': 20}))
        assert result['success']
        args, kwargs = service.return_value.storage_stats.call_args
        assert args == ('viewer', False)
        assert kwargs['created_by'] == 'qsz'
        assert kwargs['offset'] == 20

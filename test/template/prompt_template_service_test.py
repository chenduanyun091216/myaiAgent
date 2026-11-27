import json
from unittest.mock import patch

from models.llm.entities import PromptTemplate
from models.llm.templates import PromptTemplateService
from test.storage.orm_support import MemoryDatabase


class FakeRedis:
    def __init__(self, values=None):
        self.values = dict(values or {})

    def setex(self, key, _ttl, value):
        self.values[key] = value
        return True

    def get(self, key):
        return self.values.get(key)

    def delete(self, *keys):
        return sum(self.values.pop(key, None) is not None for key in keys)


def test_single_template_sync_preserves_other_redis_entries():
    from models.llm.templates import _TEMPLATE_PREFIX

    service = PromptTemplateService()
    service.mysql_client = MemoryDatabase()
    service.create_template('saved-only', 'latest', created_by='editor')
    redis = FakeRedis({f'{_TEMPLATE_PREFIX}other': 'untouched'})
    with patch('models.llm.templates.get_redis', return_value=redis):
        assert service.sync_template_to_redis('saved-only') is True

    assert redis.values[f'{_TEMPLATE_PREFIX}other'] == 'untouched'
    cached = json.loads(redis.values[f'{_TEMPLATE_PREFIX}saved-only'])
    assert cached['prompt'] == 'latest'
    assert cached['created_by'] == 'editor'


def test_single_template_sync_after_rename_removes_old_key_only():
    from models.llm.templates import _TEMPLATE_PREFIX

    service = PromptTemplateService()
    service.mysql_client = MemoryDatabase()
    service.create_template('old-name', 'updated')
    redis = FakeRedis({f'{_TEMPLATE_PREFIX}old-name': 'stale', f'{_TEMPLATE_PREFIX}other': 'untouched'})
    with patch('models.llm.templates.get_redis', return_value=redis):
        service.update_template('old-name', 'updated', new_identifier='new-name')
        service.sync_template_to_redis('new-name')

    assert f'{_TEMPLATE_PREFIX}old-name' not in redis.values
    assert json.loads(redis.values[f'{_TEMPLATE_PREFIX}new-name'])['prompt'] == 'updated'
    assert redis.values[f'{_TEMPLATE_PREFIX}other'] == 'untouched'


def test_template_tracks_latest_editor_without_changing_creator():
    service = PromptTemplateService()
    service.mysql_client = MemoryDatabase()
    service.create_template('editor-test', 'original', created_by='creator')
    assert service.list_templates()[0]['updated_by'] == 'creator'
    with patch.object(service, '_invalidate_cache'):
        service.update_template('editor-test', 'changed', updated_by='editor', new_identifier='renamed')
    template = service.get_template_by_identifier('renamed')
    assert template['created_by'] == 'creator'
    assert template['updated_by'] == 'editor'
    assert template['prompt'] == 'changed'


def test_existing_template_schema_adds_nullable_editor_idempotently():
    from sqlalchemy import create_engine, inspect, text
    from models.storage.schema import ensure_template_updated_by
    engine = create_engine('sqlite://')
    with engine.begin() as connection:
        connection.execute(text('CREATE TABLE jxai_prompt_templates (identifier VARCHAR(255), prompt TEXT)'))
        connection.execute(text("INSERT INTO jxai_prompt_templates VALUES ('legacy', 'original')"))
    ensure_template_updated_by(engine)
    ensure_template_updated_by(engine)
    assert 'updated_by' in {column['name'] for column in inspect(engine).get_columns('jxai_prompt_templates')}
    with engine.connect() as connection:
        assert connection.execute(text('SELECT prompt, updated_by FROM jxai_prompt_templates')).one() == ('original', None)
    engine.dispose()


def test_manager_template_editor_comes_from_authenticated_user():
    import asyncio
    from views import manager_view
    class Request:
        async def json(self):
            return {'identifier': 'example', 'prompt': 'changed', 'updated_by': 'spoofed'}
    with patch.object(manager_view, '_logged_in_user', return_value={'username': 'editor'}), patch.object(manager_view, 'PromptTemplateService') as service:
        service.return_value.get_template_by_identifier.return_value = {'identifier': 'example'}
        result = asyncio.run(manager_view.manager_template_update(Request(), 'example'))
        assert result['success']
        assert service.return_value.update_template.call_args.kwargs['updated_by'] == 'editor'


def test_fresh_template_schema_includes_owner_without_alter_sql():
    service = PromptTemplateService()
    service.mysql_client = MemoryDatabase()
    service._init_prompt_template_table()
    assert 'created_by' in PromptTemplate.__table__.c
    assert service.list_templates() == []


def test_template_initialization_failure_is_reported():
    class UnavailableDatabase:
        def ensure_table_exists(self, *_models):
            return False

    service = PromptTemplateService()
    service.mysql_client = UnavailableDatabase()
    try:
        service._init_prompt_template_table()
    except RuntimeError as exc:
        assert '初始化业务表失败' in str(exc)
    else:
        raise AssertionError('failed schema creation must stop initialization')


def test_single_template_sync_api_requires_approved_user_and_syncs_requested_identifier():
    import asyncio
    from config import config
    from views import template_view

    class Request:
        cookies = {config.MANAGER_COOKIE_NAME: 'signed-session'}

        async def json(self):
            return {'identifier': 'saved-only'}

    service = type('TemplateService', (), {'sync_template_to_redis': lambda self, identifier: identifier})()
    with patch.object(template_view, 'approved_manager_user', return_value={'status': 'approved', 'is_admin': False}), patch.object(
        template_view, '_template_service', return_value=service
    ):
        result = asyncio.run(template_view.sync_one_template(Request()))
    assert result == {'success': True, 'message': '已同步模板 saved-only 到 Redis'}

    with patch.object(template_view, 'approved_manager_user', return_value=None), patch.object(
        template_view, '_template_service', side_effect=AssertionError('unauthorized sync')
    ):
        result = asyncio.run(template_view.sync_one_template(Request()))
    assert result.status_code == 401


def test_historical_template_cache_cannot_restore_absent_mysql_record():
    service = PromptTemplateService()
    service.mysql_client = MemoryDatabase()
    with patch('models.llm.templates.get_redis', side_effect=AssertionError('template reads must use MySQL')):
        assert service.get_template_by_identifier('old-template') is None

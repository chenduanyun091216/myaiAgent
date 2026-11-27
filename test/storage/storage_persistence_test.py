from test.storage.statements import record_statement
import json
from contextlib import contextmanager
from datetime import date
from unittest.mock import patch

from sqlalchemy import func, select

from models.chat.repository import ChatMessage, ChatSession
from models.chat.sessions import SessionService
from models.llm.usage import record_llm_usage
from models.llm.usage_repository import UsageDaily, UsageEvent, UsageRepository
from models.manager import config as app_config
from models.manager.settings import RuntimeSetting, load_setting, save_setting
from test.storage.support import MemoryRedis, isolated_storage


def event(event_id='event-1'):
    return dict(event_id=event_id, request_date=date.today().isoformat(), namecode='alice',
                model='test-model', input_tokens=3, output_tokens=2, total_tokens=5,
                success=1, created_at=1.0)


def test_new_history_survives_cache_loss_and_context_trimming():
    with isolated_storage() as (_database, redis):
        service = SessionService()
        for index in range(65):
            service.save_message('s1', 'user', str(index))
        assert len(service.get_history('s1')) == 30
        redis.values.clear()
        assert len(service.get_full_history('s1')) == 65
        assert service.get_history('s1')[-1]['content'] == '64'
        assert service.get_history('s1', limit=2)[0]['content'] == '63'


def test_deleting_chat_removes_attachment_after_last_conversation_reference():
    import asyncio
    import tempfile
    from models.files.storage import FileStorageService
    from views import session_view

    class Request:
        cookies = {}

        def __init__(self, session_id):
            self.session_id = session_id

        async def json(self):
            return {'session_id': self.session_id}

    with isolated_storage():
        with tempfile.TemporaryDirectory() as directory:
            storage = FileStorageService(root_dir=directory)
            item = storage.save_bytes(b'doc', 'notes.txt', 'text/plain', 'alice', source='chat_upload')
            service = SessionService()
            for session_id in ('s1', 's2'):
                service.save_message(session_id, 'user', '总结附件', extra={'attachments': [{'file_id': item['file_id']}]})
                service.bind_user_session('alice', session_id)

            with patch.object(session_view, '_session_service', return_value=service), \
                    patch.object(session_view, '_manager_chat_user_async', return_value=({'username': 'alice'}, None)), \
                    patch.object(session_view, 'FileStorageService', return_value=storage):
                first = asyncio.run(session_view.session_delete(Request('s1')))
                assert first['attachments_deleted'] == 0
                assert first['attachments_preserved'] == 1
                assert storage.get_file(item['file_id'])

                last = asyncio.run(session_view.session_delete(Request('s2')))
                assert last['attachments_deleted'] == 1
                assert last['attachment_delete_failures'] == 0
                assert storage.get_file(item['file_id']) is None
                assert storage.list_files('alice')['files'] == []
                assert not storage._blob_path(item['sha256']).exists()


def test_summary_rejects_concurrent_identical_messages_after_context_is_full():
    with isolated_storage():
        service = SessionService()
        for _ in range(30):
            service.save_message('s1', 'user', 'same')
        previous = service.get_history('s1')
        service.save_message('s1', 'user', 'same')
        assert service.get_history('s1') == previous
        assert not service.trim_to_summary('s1', 'stale', [], expected_history=previous)
        assert len(service.get_full_history('s1')) == 31




def test_redis_failure_does_not_prevent_durable_reads_or_writes():
    with isolated_storage():
        service = SessionService()
        with patch('models.chat.repository.get_redis', side_effect=ConnectionError), \
                patch('models.manager.settings.get_redis', side_effect=ConnectionError), \
                patch('models.manager.config.get_redis', side_effect=ConnectionError):
            service.save_message('s1', 'user', 'persisted')
            assert service.get_history('s1')[0]['content'] == 'persisted'
            app_config.update_app_config({'rag_top_k': 22})
            assert app_config.get_app_config()['rag_top_k'] == 22


def test_stale_cache_cannot_restore_deleted_or_old_context():
    with isolated_storage() as (_database, redis):
        service = SessionService()
        service.save_message('s1', 'user', 'old')
        service.get_history('s1')
        cached = redis.values['jxai:cache:chat:s1']
        service.save_message('s1', 'assistant', 'new')
        redis.values['jxai:cache:chat:s1'] = cached
        assert service.get_history('s1')[-1]['content'] == 'new'
        service.delete_session('s1')
        assert service.get_full_history('s1') == []
        service.save_message('s1', 'user', 'recreated')
        redis.values['jxai:cache:chat:s1'] = cached
        assert service.get_history('s1') == [{'role': 'user', 'content': 'recreated'}]


def test_config_cache_cannot_override_newer_database_revision():
    with isolated_storage() as (_database, redis):
        key = app_config._KEY
        save_setting(key, {'system_prompt': 'old'})
        cached = redis.values['jxai:cache:settings:' + key]
        save_setting(key, {'system_prompt': 'new'})
        redis.values['jxai:cache:settings:' + key] = cached
        assert load_setting(key)['system_prompt'] == 'new'


def test_cache_io_does_not_hold_database_transaction():
    with isolated_storage() as (database, redis):
        service = SessionService()
        service.save_message('s1', 'user', 'persisted')
        save_setting('performance:test', {'value': 1})
        redis.values.clear()
        active = 0
        violations = []
        original_transaction = database.transaction
        original_get = redis.get
        original_setex = redis.setex

        @contextmanager
        def tracked_transaction():
            nonlocal active
            with original_transaction() as session:
                active += 1
                try:
                    yield session
                finally:
                    active -= 1

        def tracked_get(*args):
            if active:
                violations.append('get')
            return original_get(*args)

        def tracked_setex(*args):
            if active:
                violations.append('setex')
            return original_setex(*args)

        with patch.object(database, 'transaction', side_effect=tracked_transaction), \
                patch.object(redis, 'get', side_effect=tracked_get), \
                patch.object(redis, 'setex', side_effect=tracked_setex):
            for _ in range(2):
                assert load_setting('performance:test') == {'value': 1}
                assert service.get_history('s1') == [{'role': 'user', 'content': 'persisted'}]
        assert violations == []


def test_cache_miss_reads_current_revision_after_concurrent_update():
    with isolated_storage() as (_database, redis):
        service = SessionService()
        service.save_message('s1', 'user', 'old')
        service.get_history('s1')
        save_setting('performance:test', {'value': 'old'})
        load_setting('performance:test')
        stale = {key: json.dumps({**json.loads(value), 'revision': 'stale'})
                 for key, value in redis.values.items()}
        original_get = redis.get
        updated = set()

        def update_before_cache_read(key):
            if key not in updated:
                updated.add(key)
                if key.endswith('performance:test'):
                    save_setting('performance:test', {'value': 'new'})
                else:
                    service.save_message('s1', 'assistant', 'new')
                redis.values[key] = stale[key]
            return original_get(key)

        with patch.object(redis, 'get', side_effect=update_before_cache_read):
            assert load_setting('performance:test') == {'value': 'new'}
            assert service.get_history('s1')[-1]['content'] == 'new'


def test_partial_settings_preserve_unrelated_fields_and_validate_current_values():
    from models.chat.intent import update_chat_config
    with isolated_storage():
        app_config.update_app_config({'system_prompt': 'retained'})
        app_config.update_app_config({'rag_top_k': 24})
        assert app_config.get_app_config()['system_prompt'] == 'retained'
        update_chat_config({'rag_top_k': 10, 'rag_llm_top_n': 5})
        try:
            update_chat_config({'rag_top_k': 4})
        except Exception:
            pass
        else:
            raise AssertionError('current rerank count must be validated inside the transaction')
        assert load_setting('jxai:chat:router:config')['rag_top_k'] == 10


def test_manager_app_config_read_refreshes_worker_local_cache():
    import asyncio
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from unittest.mock import patch
    from sqlalchemy.ext.asyncio import create_async_engine
    from client.async_resources import async_resource_scope
    from models.manager.async_config import get_app_config
    from models.storage.database import AsyncBusinessDatabase
    from test.auth.api_response_integration_test import _AsyncRedisFixture
    from views import manager_view

    async def check(path, redis):
        async with async_resource_scope() as resources:
            resources.database = AsyncBusinessDatabase(create_async_engine(f'sqlite+aiosqlite:///{path}'))
            resources.redis = _AsyncRedisFixture(redis)
            assert (await get_app_config())['import_batch_size'] == 4
            save_setting(app_config._KEY, {'import_batch_size': 1},
                         defaults=app_config._FIELDS, normalize=app_config._normalize_app_config)
            assert (await get_app_config())['import_batch_size'] == 4
            with patch.object(manager_view, '_current_user', return_value={'is_admin': True, 'status': 'approved'}):
                response = await manager_view.manager_app_config(object())
            assert response['config']['import_batch_size'] == 1

    with TemporaryDirectory(prefix='jxai-config-cache-') as directory:
        path = Path(directory) / 'config.sqlite'
        with isolated_storage(database_path=path) as (_, redis):
            app_config.update_app_config({'import_batch_size': 4})
            asyncio.run(check(path, redis))


def test_usage_event_and_daily_aggregate_are_idempotent():
    with isolated_storage() as (database, _redis):
        repository = UsageRepository(database)
        assert repository.record(event())
        assert not repository.record(event())
        assert repository.dashboard(14)['summary']['calls'] == 1
        with database.transaction() as session:
            assert session.scalar(select(func.count()).select_from(UsageEvent)) == 1


def test_usage_transaction_rolls_back_counters_if_event_insert_fails():
    with isolated_storage() as (database, _redis):
        repository = UsageRepository(database)
        invalid = event()
        invalid['model'] = None
        try:
            repository.record(invalid)
        except Exception:
            pass
        else:
            raise AssertionError('invalid event should fail')
        assert repository.dashboard(14)['summary']['calls'] == 0
        assert repository.record(event())
        assert repository.dashboard(14)['summary']['calls'] == 1












def test_my_sql_failure_never_falls_back_to_legacy_redis_writes():
    with isolated_storage() as (database, redis):
        before = dict(redis.values)
        with patch.object(database, 'transaction', side_effect=RuntimeError('unavailable')):
            assert not record_llm_usage('test')
            try:
                SessionService().save_message('s1', 'user', 'message')
            except RuntimeError:
                pass
            else:
                raise AssertionError('failed durable storage must stop processing')
        assert redis.values == before


def test_session_get_returns_archive_not_model_summary():
    import asyncio
    from views import session_view
    class Request:
        async def json(self):
            return {'session_id': 's1'}
    with isolated_storage():
        service = SessionService()
        service.save_message('s1', 'user', 'original')
        service.bind_user_session('alice', 's1')
        service.trim_to_summary('s1', 'summary', [])
        with patch.object(session_view, '_session_service', return_value=service), \
                patch.object(session_view, '_manager_chat_user_async', return_value=({'username': 'alice'}, None)):
            result = asyncio.run(session_view.session_get(Request()))
        assert result['messages'] == [{'role': 'user', 'content': 'original'}]


def test_template_cache_miss_reads_mysql_and_sync_is_expiring():
    from models.llm.templates import PromptTemplateService
    class MySQL:
        last_error = None
        def execute_query(self, _sql, _params=None):
            _sql, _params = record_statement(_sql, _params)
            return [dict(identifier='test', prompt='body', model='test', created_by='alice',
                         temperature=0.7, top_p=1.0, expected_response_format='text')]
    class Redis(MemoryRedis):
        def scan(self, _cursor, match, count):
            return 0, []
        def setex(self, key, ttl, value):
            assert ttl == 3600
            return super().setex(key, ttl, value)
    service = PromptTemplateService()
    service.mysql_client = MySQL()
    redis = Redis()
    with patch('models.llm.templates.get_redis', return_value=redis):
        assert service.get_template_by_identifier('test')['prompt'] == 'body'
        assert service.sync_to_redis() == 1
        assert service.get_template_by_identifier('test')['created_by'] == 'alice'






def test_fresh_database_ignores_legacy_redis_business_data():
    values = {'session:s1:messages': [json.dumps({'role': 'user', 'content': 'old'})],
              'user:alice:sessions': {'s1': 'old'}, app_config._KEY: json.dumps({'rag_top_k': 26}),
              'jxai:llm_usage:events': [json.dumps(event())]}
    with isolated_storage(values) as (database, redis):
        service = SessionService()
        assert service.get_history('s1') == []
        assert service.get_user_sessions('alice') == []
        assert load_setting(app_config._KEY) == {}
        assert UsageRepository(database).dashboard(14)['summary']['calls'] == 0
        save_setting(app_config._KEY, {'rag_top_k': 22})
        assert load_setting(app_config._KEY)['rag_top_k'] == 22
        assert redis.values[app_config._KEY] == values[app_config._KEY]


def test_user_session_list_counts_archive_after_context_trimming():
    with isolated_storage():
        service = SessionService()
        service.bind_user_session('alice', 's1')
        for index in range(35):
            service.save_message('s1', 'user', str(index))
        assert service.get_user_sessions('alice')[0]['message_count'] == 35

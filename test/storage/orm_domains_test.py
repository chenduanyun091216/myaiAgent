"""Behavioral ORM regressions using isolated, real database transactions."""
import json
import tempfile
from datetime import datetime, timedelta
from unittest.mock import patch

from sqlalchemy import insert, select, func, update
from client.orm_client import ORMClient
from test.storage.support import isolated_storage


def test_users_status_sessions_and_collection_ownership():
    from models.manager.users import ManagerUserService
    with isolated_storage():
        users = ManagerUserService()
        user, error = users.register('alice', 'test-only-password', 'Alice')
        assert not error and user['status'] == 'pending'
        assert users.authenticate('alice', 'test-only-password') is None
        assert users.set_status('alice', 'approved')
        assert users.authenticate('alice', 'test-only-password')['username'] == 'alice'
        assert users.set_active_session('alice', 'session-a') == 1
        assert users.clear_active_session('alice', 'wrong-session') == 0
        assert users.get_user('alice')['active_session_id'] == 'session-a'
        assert users.clear_active_session('alice', 'session-a') == 1
        assert len(users.list_users('Alice', 'approved')) == 1
        users.ensure_collection_owner('docs', 'alice')
        users.ensure_collection_owner('docs', 'bob')
        assert users.get_collection_owner('docs') == 'alice'
        users.set_collection_owner('docs', 'bob')
        assert users.get_collection_owner('docs') == 'bob'
        assert users.delete_user('alice')


def test_workflow_owner_filter_and_run_updates():
    from models.workflow.service import WorkflowService
    from models.workflow.entities import WorkflowRun
    definition = {'version': 1, 'nodes': [{'id': 'start', 'type': 'start'}, {'id': 'end', 'type': 'end'}], 'edges': [{'source': 'start', 'target': 'end'}]}
    with isolated_storage():
        service = WorkflowService()
        first = service.create_workflow('one', '', definition, 'alice')
        service.create_workflow('two', '', definition, 'bob')
        assert [row['id'] for row in service.list_workflows('alice')] == [first['id']]
        assert len(service.list_workflows('admin', True)) == 2
        assert service.list_workflows(None) == []
        service.mysql_client.execute_update(insert(WorkflowRun.__table__).values(
            run_id='r1', workflow_id=first['id'], status='queued', input_json='{}', created_by='alice',
            worker_id=WorkflowService._ensure_worker_identity(), heartbeat_at=datetime.now(),
        ))
        assert service._claim_run('r1')
        service._update_run('r1', 'succeeded', output_json={'result': 1}, finished_at=datetime.now())
        assert service.get_run('r1')['output'] == {'result': 1}
        assert service.list_runs(first['id'])[0]['status'] == 'succeeded'
        with patch.object(service.file_storage, 'delete_by_workflow'):
            assert service.delete_workflow(first['id'])
        assert service.get_run('r1') is None


def test_template_edit_invalidates_cache_and_duplicate_identifier_is_rejected():
    from models.llm.templates import PromptTemplateService
    with isolated_storage() as (database, redis):
        service = PromptTemplateService()
        with patch('models.llm.templates.get_redis', return_value=redis):
            assert service.create_template('one', 'first', created_by='alice')
            assert service.get_template_by_identifier('one')['prompt'] == 'first'
            try:
                service.create_template('one', 'duplicate')
            except ValueError:
                pass
            else:
                raise AssertionError('duplicate identifier accepted')
            service.update_template('one', 'second')
            assert service.get_template_by_identifier('one')['prompt'] == 'second'
            service.delete_template('one')
            assert service.list_templates() == []
        with patch('models.llm.templates.get_redis', side_effect=ConnectionError):
            assert service.get_template_by_identifier('missing') is None


def test_wichat_membership_join_boundary_hidden_and_idempotent_messages():
    from models.manager.users import ManagerUserService
    from models.wichat.service import WiChatService
    with isolated_storage():
        users = ManagerUserService()
        for username in ('alice', 'bob', 'carol'):
            assert users.create_user(username, 'test-only-password')[1] is None
        chat = WiChatService()
        cid = chat.create_group('alice', 'group', ['bob'])
        first = chat.send(cid, 'alice', 'before joining', 'first')
        chat.add_group_members(cid, ['carol'], 'alice')
        assert chat.messages(cid, 'carol') == []
        second = chat.send(cid, 'alice', 'after joining', 'second')
        assert chat.send(cid, 'alice', 'after joining', 'second') == second
        assert len(chat.messages(cid, 'carol')) == 1
        chat.hide_messages('carol', [second])
        assert chat.messages(cid, 'carol') == []
        assert chat.messages(cid, 'outsider') == []
        assert len(chat.search('bob', 'joining')['messages']) == 2
        other = chat.direct('alice', 'bob')
        assert chat.send(other, 'alice', 'other chat', 'second') != second
        chat.mark_read(cid, 'bob', second)
        assert chat.conversations('bob')


def test_file_visibility_includes_received_files_and_excludes_prejoin_attachments():
    from models.files.storage import FileStorageService
    from models.wichat.entities import ChatMember, ChatAttachment
    with isolated_storage(), tempfile.TemporaryDirectory() as directory:
        storage = FileStorageService(root_dir=directory)
        private = storage.save_bytes(b'private', 'private.txt', 'text/plain', 'bob')
        received = storage.save_bytes(b'chat', 'chat.txt', 'text/plain', 'bob', source='microchat')
        database = storage.mysql_client
        database.execute_update(insert(ChatMember.__table__).values(conversation_id='chat', username='alice', joined_after=10))
        database.execute_update(insert(ChatAttachment.__table__).values(conversation_id='chat', message_id=11, file_id=received['file_id']))
        assert [item['file_id'] for item in storage.list_files('alice')['files']] == [received['file_id']]
        database.execute_update(update(ChatMember.__table__).values(joined_after=11))
        assert storage.list_files('alice')['total'] == 0
        assert storage.list_files('admin', True)['total'] == 2
        storage.update_common_download(private['file_id'], True, 'admin', True)
        assert storage.list_files('alice')['total'] == 1
        try:
            storage.delete_file(private['file_id'], 'bob')
        except PermissionError:
            pass
        else:
            raise AssertionError('common download deleted by owner')


def test_scheduler_and_strategy_claims_are_conditional_and_fresh_time_fields_work():
    from models.scheduler.service import SchedulerService
    from models.scheduler.entities import SchedulerTask
    from models.data_integration.service import DataIntegrationService
    from models.data_integration.entities import IntegrationStrategy
    with isolated_storage() as (database, _redis):
        orm = ORMClient(database)
        task_id = orm.execute_insert(insert(SchedulerTask.__table__).values(task_name='job', task_type='sql', config_json='{}', schedule_type='daily', schedule_json='{}', created_by='alice'))
        scheduler = SchedulerService(orm_client=orm)
        assert scheduler._claim_task(task_id, True)
        assert not scheduler._claim_task(task_id, True)
        for model, service_type, values in [(IntegrationStrategy, DataIntegrationService, {'source_db': 'mysql', 'source_table': 'external', 'target_db': 'mysql'})]:
            identity = orm.execute_insert(insert(model.__table__).values(strategy_name='strategy', target_table='target', created_by='alice', **values))
            service = service_type(orm_client=orm)
            assert service.get_strategy(identity)['created_by'] == 'alice'
            assert service._claim_due_strategy(identity)
            assert not service._claim_due_strategy(identity)
            assert len(service.list_strategies('alice')) == 1
            assert service.list_strategies('bob') == []


def test_prepared_knowledge_is_durable_and_old_redis_payloads_are_ignored():
    from models.vector.knowledge import KnowledgeRepository
    with isolated_storage() as (database, redis):
        redis.values['docs'] = 'old data'
        repository = KnowledgeRepository(database, redis)
        assert repository.read('docs') is None
        repository.save('docs', json.dumps([{'id': '1', 'document': 'one'}]))
        repository.save('docs', json.dumps([{'id': '2', 'document': 'two'}]), merge=True)
        redis.values.clear()
        assert len(json.loads(repository.read('docs'))) == 2


def test_orm_transaction_failure_rolls_back_all_statements_and_rejects_sql_text():
    from models.files.entities import FileGroup
    with isolated_storage() as (database, _redis):
        client = ORMClient(database)
        try:
            with client.transaction():
                client.execute_update(insert(FileGroup.__table__).values(group_id='one', name='one', created_by='alice'))
                client.execute_update(insert(FileGroup.__table__).values(group_id='two', name=None, created_by='alice'))
        except Exception:
            pass
        else:
            raise AssertionError('invalid multi-statement transaction committed')
        assert client.execute_query(select(*FileGroup.__table__.c)) == []
        try:
            client.execute_query('SELECT 1')
        except TypeError:
            pass
        else:
            raise AssertionError('business SQL text accepted')


def test_agent_studio_configuration_permissions_and_minimal_run_metadata():
    from config import config
    from agent.agent_studio.service import AgentStudioService
    from models.agent_studio.entities import StudioRun
    with tempfile.TemporaryDirectory(prefix='jxai-agent-storage-') as directory, \
            patch.object(config, 'FILE_STORAGE_DIR', directory), isolated_storage():
        service = AgentStudioService(runner=lambda *_args: {'answer': 'answer', 'trace': []})
        agent = service.create_agent({'name': 'assistant', 'instructions': 'be helpful', 'tools': ['format_sql']}, {'username': 'alice'})
        assert service.get_agent(agent['id'])['created_by'] == 'alice'
        assert service.run(agent['id'], 'private question', {'username': 'alice'})['answer'] == 'answer'
        rows = service.mysql_client.execute_query(select(*StudioRun.__table__.c))
        assert len(rows) == 1 and rows[0]['created_by'] == 'alice'
        assert 'private question' not in str(rows)
        service.publish_agent(agent['id'], {'username': 'alice'})
        assert service.get_agent(agent['id'])['api_enabled'] == 1
        assert service.delete_agent(agent['id'], {'username': 'alice'})
        assert service.mysql_client.execute_query(select(*StudioRun.__table__.c)) == []


def test_dynamic_sql_remains_native_and_system_audit_uses_orm():
    from common_tools.service import CommonToolsService
    from common_tools.entities import SqlAudit
    class NativeClient:
        last_error = None
        def execute_query(self, sql):
            assert isinstance(sql, str) and sql == 'SELECT external_value FROM external_table LIMIT 51'
            return [{'external_value': 1}]
    with isolated_storage() as (database, _redis):
        orm = ORMClient(database)
        service = CommonToolsService(mysql_client=NativeClient(), orm_client=orm)
        result = service.execute_database('alice', False, 'mysql', 'SELECT external_value FROM external_table')
        assert result['rows'] == [{'external_value': 1}]
        audits = orm.execute_query(select(*SqlAudit.__table__.c))
        assert len(audits) == 1 and audits[0]['username'] == 'alice' and audits[0]['success'] == 1

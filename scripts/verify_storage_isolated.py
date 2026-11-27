"""Start disposable local MySQL/Redis on Unix sockets and verify real transactions.

Requires installed mysqld and redis-server. Uses no configured business DB or TCP ports.
"""

import concurrent.futures
import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import redis
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

from models.chat.sessions import SessionService
from models.llm.usage_repository import UsageRepository
from models.manager.settings import load_setting, save_setting
from models.storage.database import BusinessDatabase


def verify_domain_operations(database, root, redis_client):
    from client.orm_client import ORMClient
    from models.manager.users import ManagerUserService
    from models.files.storage import FileStorageService
    from models.files.favorites import PersonalFavoritesService
    from models.wichat.service import WiChatService
    from models.llm.templates import PromptTemplateService
    from models.workflow.service import WorkflowService
    from models.scheduler.service import SchedulerService
    from models.scheduler.entities import SchedulerTask
    from models.data_integration.service import DataIntegrationService
    from models.data_integration.entities import IntegrationStrategy
    from agent.agent_studio.service import AgentStudioService
    from models.vector.knowledge import KnowledgeRepository
    from models.vector.service import VectorService
    from models.vector.entities import VectorDocument
    from common_tools.service import CommonToolsService
    from common_tools.entities import SqlAudit
    from sqlalchemy import insert, select, func
    from datetime import datetime

    orm = ORMClient(database)
    users = ManagerUserService()
    for name in ('alice', 'bob', 'carol'):
        assert users.create_user(name, 'isolated-test-only-password')[1] is None
    users.set_collection_owner('documents', 'alice')
    assert users.get_collection_owner('documents') == 'alice'
    assert users.set_active_session('alice', 'test-session')
    assert users.clear_active_session('alice', 'test-session')
    files = FileStorageService(orm, root / 'files')
    private = files.save_bytes(b'private', 'private.txt', 'text/plain', 'bob')
    shared = files.save_bytes(b'shared', 'shared.txt', 'text/plain', 'bob')
    files.update_common_download(shared['file_id'], True, 'admin', True)
    assert files.list_files('alice')['total'] == 1
    assert files.storage_stats('admin', True)['physical_files'] == 2
    group = files.create_group('group', 'bob')
    files.assign_group(private['file_id'], group['group_id'], 'bob')
    assert files.storage_stats('bob', group_id=group['group_id'])['total'] == 1
    assert files.list_groups('bob')[0]['file_count'] == 1
    favorites = PersonalFavoritesService(orm, root / 'files')
    item = favorites.create('alice', {'kind': 'text', 'title': 'note', 'content': 'body'})
    assert favorites.list('bob')['total'] == 0
    assert favorites.get('alice', item['id'])['content'] == 'body'
    chat = WiChatService(orm)
    cid = chat.create_group('alice', 'group', ['bob'])
    chat.send(cid, 'alice', 'first', 'same-key')
    chat.add_group_members(cid, ['carol'], 'alice')
    assert chat.messages(cid, 'carol') == []
    second = chat.send(cid, 'alice', 'second', 'second-key')
    assert chat.send(cid, 'alice', 'second', 'second-key') == second
    assert len(chat.messages(cid, 'carol')) == 1
    assert len(chat.conversations('bob')) == 1
    assert len(chat.search('bob', 'second')['messages']) == 1
    chat.hide_messages('carol', [second])
    assert chat.messages(cid, 'carol') == []
    templates = PromptTemplateService()
    with patch('models.llm.templates.get_redis', return_value=redis_client):
        templates.create_template('test', 'first', created_by='alice')
        templates.sync_to_redis()
        templates.update_template('test', 'second')
        assert templates.get_template_by_identifier('test')['prompt'] == 'second'
        try:
            templates.create_template('test', 'duplicate')
        except ValueError:
            pass
        else:
            raise AssertionError('MySQL duplicate template was not identified')
    definition = {'version': 1, 'nodes': [{'id': 'start', 'type': 'start'}, {'id': 'end', 'type': 'end'}], 'edges': [{'source': 'start', 'target': 'end'}]}
    workflow = WorkflowService(orm)
    created = workflow.create_workflow('workflow', '', definition, 'alice')
    assert workflow.list_workflows('bob') == []
    assert workflow.list_workflows('alice')[0]['id'] == created['id']
    agent = AgentStudioService(mysql_client=orm, runner=lambda *_: {'answer': 'answer', 'trace': []})
    created_agent = agent.create_agent({'name': 'assistant', 'instructions': 'help', 'tools': ['format_sql']}, {'username': 'alice'})
    assert agent.run(created_agent['id'], 'question', {'username': 'alice'})['answer'] == 'answer'
    task_id = orm.execute_insert(insert(SchedulerTask.__table__).values(task_name='job', task_type='sql', config_json='{}', schedule_type='daily', schedule_json='{}', created_by='alice'))
    scheduler = SchedulerService(orm_client=orm)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        assert sum(executor.map(lambda _: scheduler._claim_task(task_id, True), range(12))) == 1
    for model, service_class, fields in ((IntegrationStrategy, DataIntegrationService, {'source_db': 'mysql', 'source_table': 'external', 'target_db': 'mysql'}),):
        identity = orm.execute_insert(insert(model.__table__).values(strategy_name='strategy', target_table='target', created_by='alice', **fields))
        strategy = service_class(orm_client=orm)
        assert strategy._claim_due_strategy(identity)
        assert not strategy._claim_due_strategy(identity)
        assert len(strategy.list_strategies('alice')) == 1
    vector = VectorService(orm_client=orm, redis_client=redis_client)
    orm.execute_update(insert(VectorDocument.__table__).values(id='1', collection_name='knowledge', document='a|b|c'))
    assert vector.sync_to_redis('knowledge')['storage'] == 'mysql'
    assert len(json.loads(KnowledgeRepository(database, redis_client).read('knowledge'))) == 1
    assert vector.prepare_string_to_redis({'collection_name': 'knowledge', 'document_fields': 'document', 'document_format': 'name|type|field'})['rows'] == 1
    assert 'a|b|c' in KnowledgeRepository(database, redis_client).read('knowledge')
    CommonToolsService(orm_client=orm)._audit('alice', 'mysql', 'select', 'SELECT 1', 1, True)
    assert orm.execute_query(select(func.count().label('total')).select_from(SqlAudit))[0]['total'] == 1
    files.delete_file(private['file_id'], 'bob')
    favorites.delete('alice', item['id'])
    print('PASS isolated MySQL ORM domains: users/files/favorites/WiChat/templates/workflow/agents/scheduler/strategies/vector/knowledge/audit')


def main():
    mysqld, redis_server = shutil.which('mysqld'), shutil.which('redis-server')
    if not mysqld or not redis_server:
        raise RuntimeError('requires local mysqld and redis-server')
    processes = []
    with tempfile.TemporaryDirectory(prefix='jxai-storage-verify-', dir='/tmp') as directory:
        root = Path(directory)
        mysql_socket, redis_socket = str(root / 'mysql.sock'), str(root / 'redis.sock')
        with (root / 'services.log').open('wb') as log:
            try:
                subprocess.run([mysqld, '--no-defaults', '--initialize-insecure', '--datadir=' + str(root / 'mysql')],
                               stdout=log, stderr=log, check=True, timeout=60)
                processes.append(subprocess.Popen([mysqld, '--no-defaults', '--datadir=' + str(root / 'mysql'),
                                                   '--socket=' + mysql_socket, '--skip-networking',
                                                   '--pid-file=' + str(root / 'mysql.pid')], stdout=log, stderr=log))
                processes.append(subprocess.Popen([redis_server, '--port', '0', '--unixsocket', redis_socket,
                                                   '--save', '', '--appendonly', 'no', '--dir', str(root)], stdout=log, stderr=log))
                url = URL.create('mysql+pymysql', username='root', query={'unix_socket': mysql_socket, 'charset': 'utf8mb4'})
                admin = create_engine(url, hide_parameters=True)
                redis_client = redis.Redis(unix_socket_path=redis_socket, decode_responses=True)
                for _ in range(100):
                    try:
                        with admin.connect() as connection:
                            connection.execute(text('SELECT 1'))
                        redis_client.ping()
                        break
                    except Exception:
                        if any(process.poll() is not None for process in processes):
                            raise RuntimeError('isolated service exited')
                        time.sleep(0.1)
                else:
                    raise RuntimeError('isolated services did not become ready')
                with admin.begin() as connection:
                    connection.execute(text('CREATE DATABASE jxai_storage_test CHARACTER SET utf8mb4'))
                admin.dispose()
                engine = create_engine(url.set(database='jxai_storage_test'), pool_size=2, max_overflow=2,
                                       pool_timeout=5, pool_pre_ping=True, hide_parameters=True)
                # Reproduce the deployed configuration table before revision existed.
                from sqlalchemy import Column, MetaData, String, Table, Text
                from models.storage.schema import ensure_runtime_revision
                old_config = Table('myai_runtime_config', MetaData(),
                                   Column('key', String(191), primary_key=True),
                                   Column('value_json', Text, nullable=False))
                old_config.create(engine)
                with engine.begin() as connection:
                    connection.execute(old_config.insert().values(key='schema-test', value_json='{"saved":true}'))
                with concurrent.futures.ThreadPoolExecutor(max_workers=6) as executor:
                    list(executor.map(lambda _: ensure_runtime_revision(engine), range(12)))
                database = BusinessDatabase(engine)
                database.init_tables()
                redis_client.hset('user:alice:sessions', mapping={'legacy': 'legacy title'})
                redis_client.lpush('session:legacy:messages', json.dumps({'role': 'user', 'content': 'legacy message'}))
                with patch('models.storage.database._database', database), \
                        patch('models.chat.repository.get_redis', return_value=redis_client), \
                        patch('models.manager.settings.get_redis', return_value=redis_client):
                    assert load_setting('schema-test') == {'saved': True}
                    verify_domain_operations(database, root, redis_client)
                    service = SessionService()
                    assert service.get_full_history('legacy') == []
                    assert not service.owns_session('alice', 'legacy')
                    assert not service.owns_session('bob', 'legacy')
                    repository = UsageRepository(database)
                    def usage(index):
                        from datetime import date
                        return repository.record(dict(event_id=str(index), request_date=date.today().isoformat(),
                                                      namecode='alice', model='test', input_tokens=3, output_tokens=2,
                                                      total_tokens=5, success=1, created_at=time.time()))
                    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as executor:
                        assert all(executor.map(usage, range(40)))
                        assert not any(executor.map(usage, range(40)))
                        list(executor.map(lambda index: service.save_message('parallel', 'user', str(index)), range(60)))
                    assert repository.dashboard(14)['summary']['calls'] == 40
                    assert repository.dashboard(14)['summary']['total_tokens'] == 200
                    assert len(service.get_full_history('parallel')) == 60
                    assert len(service.get_history('parallel')) == 30
                    before = service.get_history('parallel')
                    service.save_message('parallel', 'assistant', 'new message')
                    assert not service.trim_to_summary('parallel', 'stale summary', [], expected_history=before)
                    def setting(index):
                        save_setting('myai:manager:app_config', {'field_' + str(index): index})
                    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as executor:
                        list(executor.map(setting, range(20)))
                    assert len(load_setting('myai:manager:app_config')) == 20
                    # An event failure must not leave an incremented daily counter.
                    from datetime import date
                    try:
                        repository.record(dict(event_id='invalid', request_date=date.today().isoformat(),
                                               namecode=None, model=None, input_tokens=1, output_tokens=0,
                                               total_tokens=1, success=0, created_at=time.time()))
                    except Exception:
                        pass
                    else:
                        raise AssertionError('expected transaction rollback')
                    assert repository.dashboard(14)['summary']['calls'] == 40
                    redis_client.flushdb()  # Only this script's disposable Unix-socket instance.
                    assert len(service.get_full_history('parallel')) == 61
                    assert load_setting('myai:manager:app_config')['field_19'] == 19
                    service.delete_session('parallel')
                    assert service.get_full_history('parallel') == []
                engine.dispose()
                print('PASS isolated MySQL/Redis: fresh system, concurrent history/config/usage, idempotency, rollback, cache loss')
            finally:
                for process in reversed(processes):
                    process.terminate()
                    try:
                        process.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
    print('PASS isolated services stopped and temporary data removed')


if __name__ == '__main__':
    main()

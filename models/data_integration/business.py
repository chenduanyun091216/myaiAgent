"""Bind an integration to two independently authorized MySQL connections."""

from contextlib import contextmanager

from client.mysql_client import MySQLClient
from models.data_integration.validation import DataIntegrationError, normalize_input
from models.manager.connections import resolve_data_source
from models.manager.users import ManagerUserService
from models.storage.business_sql import validate_filter
from utils.manager_auth import manager_user_has_permission


def integration_owner(username):
    user = ManagerUserService().get_user(username)
    if not manager_user_has_permission(user, 'data:integration'):
        raise DataIntegrationError('策略创建人已失去数据集成权限')
    return user


@contextmanager
def bound_integration(payload, user, *, actor=None):
    from models.data_integration.service import DataIntegrationService

    data = normalize_input(**{key: value for key, value in payload.items()
                             if key in _INPUT_FIELDS})
    if data['source_db'] != 'mysql' or data['target_db'] != 'mysql':
        raise DataIntegrationError('请选择两个已授权的 MySQL 数据源')
    try:
        def resolve(side, purpose):
            ident = payload.get(side + '_data_source_id')
            if actor and actor['username'] != user['username']:
                resolve_data_source(ident, user=actor, purpose=purpose)
            source = resolve_data_source(ident, user=user, purpose=purpose)
            validate_filter(data[side + '_table'], data['source_where' if side == 'source' else 'delete_where'], source)
            return source

        left, right = resolve('source', 'integration-read'), resolve('target', 'integration-write')
    except (ValueError, PermissionError) as exc:
        raise DataIntegrationError(str(exc)) from None
    with MySQLClient.for_source(left) as reader, MySQLClient.for_source(right) as writer:
        left_key = _physical_table(reader, left, data['source_table'])
        right_key = _physical_table(writer, right, data['target_table'])
        if left_key == right_key:
            raise DataIntegrationError('源表和目标表不能是同库同表')
        service = DataIntegrationService(mysql_client=reader, target_mysql_client=writer)
        yield service, {**data, 'source_data_source_id': left.id, 'target_data_source_id': right.id,
                        'source_data_source_version': left.version, 'target_data_source_version': right.version}


def _physical_table(client, source, table):
    rows = client.execute_query('SELECT @@server_uuid AS server_id, @@lower_case_table_names AS case_mode')
    if not rows or not rows[0].get('server_id'):
        raise RuntimeError('无法核对 MySQL 实例身份')
    names = (source.settings['schema'], table.rsplit('.', 1)[-1])
    if rows[0]['case_mode']:
        names = tuple(value.lower() for value in names)
    return (rows[0]['server_id'], *names)


_INPUT_FIELDS = {'strategy_name', 'source_db', 'source_table', 'target_db', 'target_table', 'source_where',
                 'delete_before_write', 'delete_where', 'schedule_type', 'poll_interval_minutes',
                 'daily_time', 'enabled', 'month_day'}


def execute_integration(payload, user, *, actor=None):
    with bound_integration(payload, user, actor=actor) as (service, data):
        result = service.integrate(*(data[key] for key in ('source_db', 'source_table', 'target_db',
                                   'target_table', 'source_where', 'delete_before_write', 'delete_where')))
        return {**result, **{key: value for key, value in data.items() if '_data_source_' in key}}

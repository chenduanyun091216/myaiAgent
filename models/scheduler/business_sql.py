"""Authorize and execute task SQL against the bound business source."""
import asyncio

from sqlglot import exp, parse_one
from sqlglot.errors import SqlglotError

from client.business_mysql import business_mysql
from models.manager.connections import resolve_data_source
from models.manager.users import ManagerUserService
from models.scheduler.definitions import SchedulerError, normalize_config
from models.storage.business_sql import validate_select, validate_statement
from utils.async_boundary import call_service
from utils.manager_auth import manager_user_has_permission


def _spec(config):
    options = normalize_config('sql', config)
    sql = options['sql_text']
    mode = options['mode']
    if mode == 'auto':
        try:
            statement = parse_one(sql, read='mysql')
        except SqlglotError:
            raise ValueError('无法识别当前 MySQL 语句') from None
        mode = 'query' if isinstance(statement, (exp.Select, exp.SetOperation)) else 'update'
    return options['data_source_id'], sql, mode, 'scheduler' if mode == 'query' else 'scheduler-write'


def _owner(username):
    user = ManagerUserService().get_user(username)
    if not manager_user_has_permission(user, 'data:scheduler'):
        raise SchedulerError('任务创建人已失去定时调度权限')
    return user


def authorize_scheduled_sql(config, owner, *, actor=None):
    try:
        ident, sql, mode, purpose = _spec(config)
        user = _owner(owner)
        if actor and actor['username'] != owner:
            resolve_data_source(ident, user=actor, purpose=purpose)
        source = resolve_data_source(ident, user=user, purpose=purpose)
        (validate_select if mode == 'query' else validate_statement)(sql, source)
    except (ValueError, PermissionError) as exc:
        raise SchedulerError(str(exc)) from None


async def execute_scheduled_sql(task):
    from models.scheduler.execution import _json_value

    try:
        ident, sql, mode, purpose = _spec(task['config'])
        user = await call_service(_owner, task['created_by'])
        async with business_mysql(ident, user=user, purpose=purpose) as (client, source):
            async with asyncio.timeout(task.get('timeout_seconds', 300)):
                if mode == 'query':
                    expression = validate_select(sql, source)
                    preview = []
                    count = 0
                    async with client.stream_query(expression.sql(dialect='mysql')) as (columns, rows):
                        async for row in rows:
                            count += 1
                            if len(preview) < 20:
                                preview.append(dict(zip(columns, (_json_value(value) for value in row))))
                    return f'查询返回 {count} 行', {'mode': mode, 'row_count': count, 'preview': preview,
                                                  'data_source_id': source.id, 'data_source_version': source.version}
                validate_statement(sql, source)
                count = await client.execute_update(sql)
                return f'执行完成，影响 {count} 行', {'mode': mode, 'affected_rows': count,
                                                    'data_source_id': source.id, 'data_source_version': source.version}
    except (ValueError, PermissionError) as exc:
        raise SchedulerError(str(exc)) from None

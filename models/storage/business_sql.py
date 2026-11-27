"""Validate the scope of a single business read query before execution."""

from sqlglot import exp, parse
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.scope import traverse_scope


def validate_select(sql, data_source):
    if not isinstance(sql, str) or not sql.strip():
        raise ValueError('请输入查询 SQL')
    try:
        statements = [item for item in parse(sql, read='mysql') if item is not None and not isinstance(item, exp.Semicolon)]
        if len(statements) != 1 or not isinstance(statements[0], (exp.Select, exp.SetOperation)):
            raise ValueError('当前入口仅支持单条只读查询')
        expression = statements[0]
        if any(expression.find_all(exp.Into, exp.Lock)):
            raise ValueError('只读查询不支持写出结果或锁定业务行')
        tables = set(data_source.settings['tables'])
        schema = data_source.settings['schema']
        for scope in traverse_scope(expression):
            for _, source in scope.selected_sources.values():
                if isinstance(source, exp.Table) and (
                        not isinstance(source.this, exp.Identifier) or source.catalog
                        or source.db not in ('', schema) or source.name not in tables):
                    raise PermissionError('查询引用了未授权的库或表')
    except SqlglotError:
        raise ValueError('无法识别当前 MySQL 查询结构') from None
    return expression


def require_table(name, source):
    if not isinstance(name, str):
        raise PermissionError('请指定已授权的业务表')
    parts = name.split('.')
    if len(parts) == 2 and parts[0] == source.settings['schema']:
        parts = parts[1:]
    if len(parts) != 1 or parts[0] not in source.settings['tables']:
        raise PermissionError('未授权访问此业务表')


def validate_statement(sql, source, *, ddl=False):
    try:
        statements = [item for item in parse(sql, read='mysql') if item is not None and not isinstance(item, exp.Semicolon)]
        allowed = (exp.Insert, exp.Update, exp.Delete)
        if ddl:
            allowed += (exp.Alter, exp.Drop, exp.TruncateTable, exp.Create)
        if len(statements) != 1 or not isinstance(statements[0], allowed):
            raise ValueError('仅允许对已授权业务表执行单条写入语句')
        query = statements[0]
        if isinstance(query, (exp.Create, exp.Alter, exp.Drop)) and query.kind not in {'TABLE', 'VIEW', 'INDEX'}:
            raise ValueError('数据源写入仅支持业务表、视图或索引变更')
        if query.find(exp.Into) or query.find(exp.Command):
            raise ValueError('写入语句包含不支持的操作')
        tables = list(query.find_all(exp.Table))
        if not tables:
            raise ValueError('写入语句必须指定业务表')
        for table in tables:
            if table.catalog or not isinstance(table.this, exp.Identifier):
                raise PermissionError('未授权访问此业务表')
            require_table('.'.join(filter(None, (table.db, table.name))), source)
    except SqlglotError:
        raise ValueError('无法识别当前 MySQL 写入语句') from None
    return query


def validate_generated_sql(sql, source, *, ddl=False):
    from sqlglot import Tokenizer, TokenType
    tokens = Tokenizer(dialect='mysql').tokenize(sql)
    for index in range(len(tokens) - 2, -1, -1):
        token, following = tokens[index:index + 2]
        if token.token_type == TokenType.MOD and following.text == 's' and following.start == token.end + 1:
            sql = sql[:token.start] + '?' + sql[following.end + 1:]
    if sql.lstrip().upper().startswith('SELECT'):
        return validate_select(sql, source)
    return validate_statement(sql, source, ddl=ddl)


def validate_filter(table, condition, source):
    require_table(table, source)
    if condition:
        quoted = '.'.join('`' + part.replace('`', '``') + '`' for part in table.split('.'))
        validate_select(f'SELECT 1 FROM {quoted} WHERE ({condition})', source)

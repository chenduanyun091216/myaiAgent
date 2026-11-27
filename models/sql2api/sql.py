"""Named SQL templates with driver binding and existing read-query validation."""
import re
import math
from sqlglot import Tokenizer, TokenType, exp, parse_one
from sqlglot.errors import SqlglotError
from common_tools.service import CommonToolsService

PARAM = re.compile(r'\$\{([A-Za-z_][A-Za-z0-9_]*)\}')


def prepare(sql, database, values=None):
    try:
        return _prepare(sql, database, values)
    except SqlglotError:
        raise ValueError('SQL 解析失败，请检查语法与所选数据库方言') from None


def _mark_parameters(sql, database):
    markers, parts = {}, []
    index = 0
    while index < len(sql):
        if sql.startswith('--', index) or (database == 'mysql' and sql[index] == '#'):
            end = sql.find('\n', index)
            end = len(sql) if end < 0 else end
            parts.append(sql[index:end])
            index = end
        elif sql.startswith('/*', index):
            end = sql.find('*/', index + 2)
            end = len(sql) if end < 0 else end + 2
            parts.append(sql[index:end])
            index = end
        elif sql[index] in "'\"`":
            quote, start = sql[index], index
            index += 1
            while index < len(sql):
                if database == 'mysql' and sql[index] == '\\':
                    index += min(2, len(sql) - index)
                elif sql[index] == quote and index + 1 < len(sql) and sql[index + 1] == quote:
                    index += 2
                elif sql[index] == quote:
                    index += 1
                    break
                else:
                    index += 1
            quoted = sql[start:index]
            if quote == "'" and len(quoted) >= 2 and quoted[-1] == "'":
                inner = quoted[1:-1]
                matches = list(PARAM.finditer(inner))
                if matches:
                    if '${' in PARAM.sub('', inner):
                        raise ValueError('参数格式必须为 ${英文参数名}')
                    expressions, cursor = [], 0
                    for match in matches:
                        literal = inner[cursor:match.start()]
                        if literal:
                            expressions.append("'" + literal + "'")
                        key = f'jxai_sql2api_bind_{len(markers)}'
                        if key in sql:
                            raise ValueError('SQL 包含保留的参数标识')
                        markers[key] = match.group(1)
                        expressions.append(key)
                        cursor = match.end()
                    literal = inner[cursor:]
                    if literal:
                        expressions.append("'" + literal + "'")
                    if len(expressions) == 1:
                        parts.append(expressions[0])
                    elif database == 'mysql':
                        parts.append('CONCAT(' + ', '.join(expressions) + ')')
                    else:
                        parts.append(' || '.join(expressions))
                    continue
                if '${' in inner:
                    raise ValueError('参数格式必须为 ${英文参数名}')
            parts.append(quoted)
        elif sql.startswith('${', index):
            match = PARAM.match(sql, index)
            if not match:
                raise ValueError('参数格式必须为 ${英文参数名}')
            key = f'jxai_sql2api_bind_{len(markers)}'
            if key in sql:
                raise ValueError('SQL 包含保留的参数标识')
            markers[key] = match.group(1)
            parts.append(key)
            index = match.end()
        else:
            parts.append(sql[index])
            index += 1
    return ''.join(parts), markers


def _prepare(sql, database, values=None):
    if not isinstance(database, str) or database not in {'mysql'}:
        raise ValueError('数据库仅支持 MySQL')
    if not isinstance(sql, str) or not sql.strip() or len(sql) > 50000:
        raise ValueError('SQL 不能为空且不能超过 50000 字符')
    # Preserve quoted text and comments so marker-like text there is ignored.
    marked, markers = _mark_parameters(sql, database)
    tokens = Tokenizer(dialect=database).tokenize(marked)
    binds = [token for token in tokens if token.token_type == TokenType.VAR and token.text in markers]
    used = [markers[token.text] for token in binds]
    if len(binds) != len(markers):
        raise ValueError('${params} 必须独立作为值使用，不能放在引号或注释中')
    normalized = marked
    for index, token in reversed(list(enumerate(binds))):
        normalized = normalized[:token.start] + f':s2a_{index}' + normalized[token.end + 1:]
    kind, normalized = CommonToolsService.classify_sql(normalized, database)
    if kind not in {'select', 'with'}:
        raise ValueError('sql2api 仅允许 SELECT 或只读 WITH 查询')
    query = parse_one(normalized, read=database)
    if not isinstance(query, exp.Query):
        raise ValueError('只允许单条只读查询')
    for node in query.walk():
        if isinstance(node, (exp.DML, exp.DDL, exp.Into, exp.Lock, exp.Command, exp.Anonymous, exp.Parameter, exp.PropertyEQ)):
            raise ValueError('查询不能包含写入、锁、变量赋值或自定义函数')
        if isinstance(node, exp.Placeholder) and any(isinstance(parent, (exp.Table, exp.Identifier)) for parent in _parents(node)):
            raise ValueError('参数只能绑定值，不能替代表名或字段名')
    placeholders = list(query.find_all(exp.Placeholder))
    if len(placeholders) != len(used) or {node.name for node in placeholders} != {f's2a_{index}' for index in range(len(used))}:
        raise ValueError('SQL 参数必须统一使用 ${params} 格式')
    names = list(dict.fromkeys(used))
    if values is None:
        return names, normalized, {}
    if not isinstance(values, dict) or set(values) != set(names):
        raise ValueError('入参必须与 SQL 参数一致：' + ', '.join(names))
    if any(value is not None and not isinstance(value, (str, int, float, bool)) for value in values.values()):
        raise ValueError('参数仅支持字符串、数字、布尔或 null')
    if any(isinstance(value, float) and not math.isfinite(value) for value in values.values()):
        raise ValueError('数字参数必须为有限值')
    params = {f's2a_{index}': values[name] for index, name in enumerate(used)}
    normalized = normalized.replace('%', '%%')
    native_tokens = Tokenizer(dialect=database).tokenize(normalized)
    for index in range(len(native_tokens) - 2, -1, -1):
        token, name = native_tokens[index], native_tokens[index + 1]
        if token.token_type == TokenType.COLON and name.text in params:
            normalized = normalized[:token.start] + '%(' + name.text + ')s' + normalized[name.end + 1:]
    return names, normalized, params


def _parents(node):
    while node.parent is not None:
        node = node.parent
        yield node

"""Request-scoped categorical evidence with bounded reads and short Redis caching."""
import json
import logging
import re
import time

from redis.exceptions import RedisError
from sqlglot import exp, parse_one
from sqlglot.optimizer.scope import Scope, traverse_scope

from client.redis_client import get_redis
from models.database_workbench.ai_sql_index import AiSqlSchemaIndex, _CACHE_DETAIL, _schema_fingerprint


logger = logging.getLogger(__name__)
_CATEGORY = re.compile(r'gender|sex|status|category|city|region|province|enabled|is_active|性别|状态|类别|类型|城市|地区|省份|等级|标志', re.I)


def _comment_values(description):
    """Recognize explicit lists/mappings, not incidental words in prose."""
    text = description.strip().rstrip('。；;')
    labelled = re.fullmatch(r'[^:：()（）\n]{1,40}[:：]\s*([^()（）\n]+)', text)
    parenthesized = re.fullmatch(r'[^()（）\n]{1,40}[（(]([^()（）\n]+)[）)]', text)
    if labelled or parenthesized:
        text = (labelled or parenthesized).group(1).strip()
    tokens = re.split(r'[、,，/|]', text)
    if not 2 <= len(tokens) <= 16:
        return []
    if not labelled and not parenthesized and not all(
        re.fullmatch(r"\s*(?:['\"].+['\"]|[-\w]+\s*[:：=]\s*.+)\s*", token) for token in tokens
    ):
        return []
    values = []
    for token in tokens:
        token = token.strip()
        mapping = re.fullmatch(r"(['\"]?[-\w]+['\"]?)\s*[:：=]\s*[^:：=]+", token)
        value = (mapping.group(1) if mapping else token).strip(" '\"")
        if not value or len(value) > 64 or re.search(r'\s|[()（）:：=;；。]|例如|包括|等等|可为|可能', value):
            return []
        values.append(value)
    return list(dict.fromkeys(values))


class AiSqlValueSampler:
    def __init__(self, source, redis_client=None):
        self.source = source
        self.redis = redis_client

    def sample(self, database, question, objects):
        result = {}
        selected = 0
        for item in objects:
            for column in item.get('columns') or []:
                name = column['name']
                description = str(column.get('comment') or '')
                gender = bool(re.search(r'gender|sex|性别', name + ' ' + description, re.I))
                relevant = name.casefold() in question.casefold() or (description and description in question)
                relevant = relevant or (gender and bool(re.search(r'男|女|男性|女性', question)))
                if not relevant or not _CATEGORY.search(name + ' ' + description):
                    continue
                column_type = str(column.get('type') or '')
                declared = re.findall(r"'((?:''|[^'])*)'", column_type) if column_type.lower().startswith('enum(') else []
                declared = [value.replace("''", "'") for value in declared] or _comment_values(description)
                if not declared and (
                    item.get('type') not in {'TABLE', 'BASE TABLE'}
                    or re.search(r'BLOB|CLOB|TEXT|JSON|XML|LONG', column_type, re.I)
                ):
                    continue
                if selected >= 3:
                    return result
                selected += 1
                if declared:
                    result.setdefault(item['name'], {})[name] = declared[:16]
                    continue
                prefix = AiSqlSchemaIndex._prefix(database)
                version = _schema_fingerprint({'table': item, 'column': name})
                key = f'{prefix}:values:{version}'
                client = self.redis
                try:
                    client = client if client is not None else get_redis()
                    raw = client.get(key)
                    cached = json.loads(raw) if raw else None
                except (RedisError, ValueError, TypeError, AttributeError, RuntimeError):
                    cached = None
                if isinstance(cached, list):
                    values = cached
                else:
                    try:
                        sampled = self.source.ai_sql_column_values(database, item['name'], name)
                    except Exception:
                        logger.warning('AI SQL 枚举样本读取失败: database=%s', database)
                        continue
                    values = [str(value) for value in sampled if value is not None and len(str(value)) <= 64][:16]
                    try:
                        if client is not None:
                            client.eval(_CACHE_DETAIL, 2, key, f'{prefix}:values:recent', json.dumps(values, ensure_ascii=False), 300, time.time(), 64)
                    except (RedisError, AttributeError):
                        logger.warning('AI SQL 枚举样本缓存写入失败: database=%s', database)
                if values:
                    result.setdefault(item['name'], {})[name] = values
        return result


def _enum_sources(column, scope, metadata, seen=frozenset()):
    """Resolve a predicate column in its SELECT scope, including CTE renames."""
    if scope is None:
        return []
    key = (id(scope), column.table.casefold(), column.name.casefold())
    if key in seen:
        raise ValueError('枚举条件字段来源存在循环，无法确认真实取值')
    seen = seen | {key}
    candidates = []
    matched = False
    for alias, (_node, source) in scope.selected_sources.items():
        if column.table and alias.casefold() != column.table.casefold():
            continue
        if isinstance(source, exp.Table):
            name = next((name for name in metadata if name.casefold() == source.name.casefold()), None)
            field = (metadata.get(name) or {}).get(column.name.casefold())
            matched = matched or bool(field)
            if field and _CATEGORY.search(field['name'] + ' ' + str(field.get('comment') or '')):
                candidates.append((name, field['name'].casefold()))
        elif isinstance(source, Scope):
            for index, projection in enumerate(source.expression.selects):
                output = source.outer_columns[index] if index < len(source.outer_columns) else projection.alias_or_name
                if output.casefold() != column.name.casefold():
                    continue
                matched = True
                expression = projection.unalias()
                if isinstance(expression, (exp.Min, exp.Max)):
                    expression = expression.this
                if isinstance(expression, exp.Column):
                    candidates.extend(_enum_sources(expression, source, metadata, seen))
                elif not isinstance(expression, (exp.Count, exp.Sum, exp.Avg)) and any(_enum_sources(value, source, metadata, seen) for value in expression.find_all(exp.Column)):
                    raise ValueError('枚举条件引用了计算后的字段，请使用原始枚举字段比较')
    if not matched and scope.parent is not None and scope.can_be_correlated:
        return _enum_sources(column, scope.parent, metadata, seen)
    return candidates


def validate_sampled_values(database, sql, question, objects, samples):
    """Never silently substitute a categorical code invented by the model."""
    tree = parse_one(sql, read=database)
    scopes = {id(node): scope for scope in traverse_scope(tree) for node in scope.walk()}
    metadata = {item['name']: {column['name'].casefold(): column for column in item.get('columns') or []} for item in objects}
    for comparison in tree.walk():
        if isinstance(comparison, (exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE)):
            pairs = [(comparison.this, comparison.expression), (comparison.expression, comparison.this)]
        elif isinstance(comparison, exp.In):
            pairs = [(comparison.this, value) for value in comparison.expressions]
        elif isinstance(comparison, exp.Case) and isinstance(comparison.this, exp.Column):
            pairs = [(comparison.this, condition.this) for condition in comparison.args.get('ifs') or []]
        elif isinstance(comparison, exp.DecodeCase) and comparison.expressions:
            pairs = [(comparison.expressions[0], value) for value in comparison.expressions[1:-1:2]]
        else:
            continue
        for column, literal in pairs:
            if not isinstance(column, exp.Column) or not isinstance(literal, exp.Literal):
                continue
            candidates = _enum_sources(column, scopes.get(id(comparison)), metadata)
            if not candidates:
                continue
            if len(candidates) > 1:
                raise ValueError('枚举条件所属表无法唯一确认，请补充字段所属表')
            table, field_name = candidates[0]
            value = str(literal.this)
            field = metadata[table][field_name]
            description = str(field.get('comment') or '')
            explicit = any(quote + value + quote in question for quote in ('"', "'"))
            field_names = [column.name, field['name'], description] if description else [column.name, field['name']]
            explicit = explicit or any(re.search(rf'{re.escape(field)}\s*(?:等于|为|是|=)\s*{re.escape(value)}(?![\w])', question) for field in field_names)
            observed = samples.get(table, {}).get(field['name'], [])
            if observed and value not in observed and not explicit:
                raise ValueError(f'字段 {column.name} 的条件取值与已观察样本不一致，请确认真实取值')
            if value not in observed and not explicit and value not in description:
                raise ValueError(f'字段 {column.name} 的条件取值缺少依据，请确认实际取值或编码含义')
            mapping = re.search(rf'(?<!\d){re.escape(value)}\s*(?:[:：=－-]|表示|代表|为|是)\s*\w+', description)
            if re.fullmatch(r'-?\d+(?:\.\d+)?', value) and not explicit and not mapping:
                raise ValueError(f'字段 {column.name} 的数字编码没有业务映射依据，请补充编码含义')

"""Conservative schema-linked rules; unsupported wording falls through to the SQL chain.

Plan assembly and aggregate/filter intent patterns adapted from NQL planner.py,
ml_planner.py and builder.py, commit 26b823f33d15d2176de961882b5c8164b0695c01.
Copyright (c) 2026 MANIKANTA, MIT; see docs/third-party/NQL-LICENSE.txt.
Chinese schema linking and SQLGlot rendering are project adaptations.
"""
import re

from sqlglot import exp


_OPERATORS = {
    '大于等于': exp.GTE, '小于等于': exp.LTE, '不等于': exp.NEQ,
    '大于': exp.GT, '超过': exp.GT, '小于': exp.LT, '少于': exp.LT, '等于': exp.EQ,
    '>=': exp.GTE, '<=': exp.LTE, '!=': exp.NEQ, '<>': exp.NEQ,
    '>': exp.GT, '<': exp.LT, '=': exp.EQ,
}
_OPERATOR_PATTERN = '|'.join(re.escape(value) for value in _OPERATORS)
_COLUMN = r'@C\d+@'
_COLUMN_LIST = rf'{_COLUMN}(?:(?:和|、|,|，|与){_COLUMN})*'
_NUMBER = r'-?\d+(?:\.\d+)?'
_NUMERIC_TYPE = re.compile(r'^(?:TINYINT|SMALLINT|MEDIUMINT|BIGINT|INT|INTEGER|NUMBER|NUMERIC|DECIMAL|FLOAT|DOUBLE|REAL)\b', re.I)
_TEXT_TYPE = re.compile(r'CHAR|TEXT|CLOB|STRING|ENUM|UUID', re.I)


def _aliases(item, table=False):
    values = {str(item.get('name') or '').strip()}
    comment = str(item.get('comment') or '').strip()
    if comment and len(comment) <= 40:
        values.add(comment)
        if table and comment.endswith('表') and len(comment) > 1:
            values.add(comment[:-1])
    return {value for value in values if value}


def _alias_pattern(alias):
    escaped = re.escape(alias)
    # Chinese words have no whitespace boundaries. English identifiers do.
    if re.fullmatch(r'[\w$]+', alias, re.ASCII):
        return rf'(?<![A-Za-z0-9_$]){escaped}(?![A-Za-z0-9_$])'
    return escaped


def _replace_aliases(text, aliases):
    if not aliases:
        return text
    lookup = {alias.casefold(): marker for alias, marker in aliases.items()}
    pattern = '|'.join(_alias_pattern(alias) for alias in sorted(aliases, key=len, reverse=True))
    return re.sub(pattern, lambda match: lookup[match.group().casefold()], text, flags=re.I)


def _build_sql(database, table, projections, filters, group, sort, limit):
    """Render the NQL-style plan with AST nodes rather than interpolated SQL values."""
    query = exp.select(*projections).from_(exp.Table(this=exp.to_identifier(table['name'], quoted=True)))
    if filters:
        query = query.where(exp.and_(*filters))
    if group:
        query = query.group_by(*group)
    if sort:
        query = query.order_by(exp.Ordered(this=sort[0], desc=sort[1]))
    if limit is not None:
        query = query.limit(limit)
    return query.sql(dialect=database)


def plan_simple_sql(database, question, objects, context_table=None):
    """Return SQL only when every part of a supported single-table request is understood."""
    text = question.strip().strip('？?。!！').replace('`', '')
    if '@' in text:
        return None
    # Accept only exact schema aliases for both the dimension and the counted entity.
    # Unknown qualifiers (e.g. 在职) must still fall through instead of being ignored.
    if context_table:
        table = next((item for item in objects if item['name'] == context_table), None)
        if table:
            columns = [field for field in table.get('columns') or [] if any(
                re.fullmatch(r'(?:请|查一下|查询|统计)?各' + re.escape(dimension) + r'(?:的)?' + re.escape(entity) + r'(?:人数|数量|数)(?:统计)?', text)
                for dimension in _aliases(field) for entity in _aliases(table, table=True)
            )]
            if len(columns) == 1:
                group = exp.column(columns[0]['name'], quoted=True)
                return _build_sql(database, table, [group, exp.alias_(exp.Count(this=exp.Star()), 'count', quoted=True)], [], [group], None, None)
    values = []

    def literal(match):
        values.append(match.group()[1:-1])
        return f'@V{len(values) - 1}@'

    text = re.sub(r"'[^']*'|\"[^\"]*\"", literal, text)
    # Require an explicitly named, unambiguous table. Retrieval rank is insufficient.
    column_mentions = [
        (match.start(), match.end())
        for item in objects for field in item.get('columns') or [] for alias in _aliases(field)
        for match in re.finditer(_alias_pattern(alias), text, re.I)
    ]
    matched = []
    for item in objects:
        aliases = _aliases(item, table=True)
        mentions = [
            match
            for alias in aliases for match in re.finditer(_alias_pattern(alias), text, re.I)
            if not any(start <= match.start() and end >= match.end() and end - start > len(match.group()) for start, end in column_mentions)
        ]
        if mentions:
            matched.append((item, mentions))
    if len(matched) != 1:
        return None
    table, mentions = matched[0]
    mention = min(mentions, key=lambda match: (match.start(), -len(match.group())))
    text = text[:mention.start()] + '@T@' + text[mention.end():]
    column_aliases = {}
    ambiguous_aliases = set()
    columns = table.get('columns') or []
    for index, column in enumerate(columns):
        for alias in _aliases(column):
            key = alias.casefold()
            if key in column_aliases and column_aliases[key] != f'@C{index}@':
                ambiguous_aliases.add(key)
            column_aliases[key] = f'@C{index}@'
    if any(re.search(_alias_pattern(alias), text, re.I) for alias in ambiguous_aliases):
        return None
    text = _replace_aliases(text, column_aliases)
    text = re.sub(r'\s+', '', text)
    text = re.sub(r'^(?:请帮我|帮我|请)', '', text)
    text = re.sub(r'^(?:count|howmany)@T@$', '@T@数量', text, flags=re.I)
    text = re.sub(r'^(?:(?:查询|查一下))?有多少@T@$', '@T@数量', text)
    aggregate_request = bool(re.match(r'^(?:统计|计算)', text))

    def column(marker):
        return columns[int(marker[2:-1])]

    def sql_column(marker):
        return exp.column(column(marker)['name'], quoted=True)

    limit = None
    limit_match = re.search(r'(?:前(\d+)(?:条|行)(?:记录)?|limit(\d+))$', text, re.I)
    if limit_match:
        limit = int(next(value for value in limit_match.groups() if value is not None))
        if not 1 <= limit <= 1000:
            return None
        text = text[:limit_match.start()]
    sort = None
    sort_match = re.search(rf'(?:按|orderby)({_COLUMN})(升序|降序|asc|desc)(?:排序)?$', text, re.I)
    if sort_match:
        sort = (sql_column(sort_match.group(1)), sort_match.group(2).lower() in {'降序', 'desc'})
        text = text[:sort_match.start()]

    filters = []
    invalid_filter = False

    def filter_clause(match):
        nonlocal invalid_filter
        marker, operator, value = match.group(1), match.group(2), match.group(3)
        metadata = column(marker)
        numeric = bool(_NUMERIC_TYPE.search(str(metadata.get('type') or '')))
        textual = bool(_TEXT_TYPE.search(str(metadata.get('type') or '')))
        if value.startswith('@V'):
            if not textual:
                invalid_filter = True
            literal_value = exp.Literal.string(values[int(value[2:-1])])
        elif numeric and re.fullmatch(_NUMBER, value):
            literal_value = exp.Literal.number(value)
        else:
            if not textual or re.search(r'数量|总数|或|且|并|和|排除|最近|以及|不含|大于|小于|等于', value):
                invalid_filter = True
            # Numeric tokens in textual fields remain strings (e.g. a postal code).
            literal_value = exp.Literal.string(value)
        filters.append(_OPERATORS[operator](this=sql_column(marker), expression=literal_value))
        return '@F@'

    text = re.sub(rf'({_COLUMN})({_OPERATOR_PATTERN})(@V\d+@|{_NUMBER})(?![\d.])', filter_clause, text)
    text = re.sub(
        rf'({_COLUMN})(等于|不等于|=|!=|<>)([\u4e00-\u9fffA-Za-z_][\u4e00-\u9fffA-Za-z0-9_-]{{0,63}}?)'
        rf'(?=的(?:记录|数量|总数)|(?:且|并且|和|and){_COLUMN}|按{_COLUMN}|$)',
        filter_clause, text,
    )
    if invalid_filter:
        return None
    # Only conjunctions are accepted. Any unsupported predicate remains in the text.
    text = re.sub(r'@F@(?:(?:且|并且|和|and)@F@)*', '@F@', text, flags=re.I)
    text = re.sub(r'(?:中|其中|where)?@F@(?:的)?(?:记录)?', '', text, flags=re.I)
    if text.count('@T@') != 1:
        return None

    group = None
    group_match = re.search(rf'按({_COLUMN})(?:分组)?', text)
    if group_match:
        group = [sql_column(group_match.group(1))]
        text = text[:group_match.start()] + text[group_match.end():]

    text = re.sub(r'^(?:查询|查一下|查看|显示|列出|统计|计算|show|list|select)', '', text, flags=re.I)
    if text.startswith('@T@'):
        body = text[3:]
    else:
        return None
    body = re.sub(r'^(?:的|中)', '', body)
    projections = []
    aggregate = False
    if re.fullmatch(r'(?:有多少(?:条|行|个|人)?(?:记录)?|数量|总数|条数|记录数|count)', body, re.I):
        projections = [exp.alias_(exp.Count(this=exp.Star()), 'count', quoted=True)]
        aggregate = True
    else:
        aggregation = re.fullmatch(rf'({_COLUMN})(?:的)?(总和|合计|总金额|平均值|平均|最大值|最小值)', body)
        aggregate_parts = aggregation.groups() if aggregation else None
        prefix_aggregation = re.fullmatch(rf'(总|合计|平均|最大|最小)({_COLUMN})', body)
        if prefix_aggregation:
            operation, marker = prefix_aggregation.groups()
            operation = {'总': '总和', '最大': '最大值', '最小': '最小值'}.get(operation, operation)
            aggregate_parts = marker, operation
        if aggregate_parts:
            marker, operation = aggregate_parts
            if not _NUMERIC_TYPE.search(str(column(marker).get('type') or '')):
                return None
            function = {'平均值': exp.Avg, '平均': exp.Avg, '最大值': exp.Max, '最小值': exp.Min}.get(operation, exp.Sum)
            projections = [exp.alias_(function(this=sql_column(marker)), 'value', quoted=True)]
            aggregate = True
        elif re.fullmatch(_COLUMN_LIST, body):
            projections = [sql_column(marker) for marker in re.findall(_COLUMN, body)]
        elif body in {'', '记录', '所有记录', '全部记录', '所有', '全部'}:
            projections = [exp.column(item['name'], quoted=True) for item in columns]
        else:
            return None
    if group:
        if not aggregate:
            return None
        projections = group + projections
    if aggregate_request and not aggregate:
        return None
    if sort and aggregate:
        # Ordering aggregate output needs an explicit result/metric reference.
        return None
    if not projections:
        return None
    return _build_sql(database, table, projections, filters, group, sort, limit if limit is not None else (None if aggregate else 100))

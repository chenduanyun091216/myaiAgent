"""Authorized MySQL reads for Chat and native Agent tools."""

import asyncio
import json

from sqlglot import exp

from client.business_mysql import business_mysql
from client.llm_client import get_llm_client
from models.storage.business_sql import validate_select
from models.chat.query_prompts import aget_query_retrieval_prompt
from utils.async_boundary import call_service


_MAX_ROWS = 100


async def query_rows(client, source, sql, params=None):
    expression = validate_select(sql, source)
    limit = expression.args.get('limit')
    if limit is None or not limit.expression.is_int or int(limit.expression.this) > _MAX_ROWS + 1:
        expression = expression.limit(_MAX_ROWS + 1)
    if expression.find(exp.Parameter, exp.SessionParameter):
        raise ValueError('不支持会话变量')
    bound = list(expression.find_all(exp.Placeholder))
    if any(item.this is not None for item in bound) or len(bound) != len(params or []):
        raise ValueError('查询参数数量或类型不匹配')
    sql = expression.sql(dialect='mysql', comments=False)
    if bound:
        from sqlglot import Tokenizer, TokenType

        placeholders = [token.start for token in Tokenizer(dialect='mysql').tokenize(sql)
                        if token.token_type == TokenType.PLACEHOLDER]
        segments, start = [], 0
        for position in placeholders:
            segments.append(sql[start:position].replace('%', '%%'))
            start = position + 1
        segments.append(sql[start:].replace('%', '%%'))
        sql = '%s'.join(segments)
    async with asyncio.timeout(20):
        rows, columns = await client.execute_query_with_columns(sql, params if bound else None)
    return rows[:_MAX_ROWS], columns, len(rows) > _MAX_ROWS


async def _schema(client, source, question):
    names = source.settings['tables']
    if len(names) > 64:
        names = [name for name in names if name.casefold() in question.casefold()][:64]
    if not names:
        return {}
    markers = ','.join('%s' for _ in names)
    rows = await client.execute_query(
        'SELECT TABLE_NAME AS table_name,COLUMN_NAME AS column_name,COLUMN_TYPE AS column_type '
        f'FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=%s AND TABLE_NAME IN ({markers}) '
        'ORDER BY TABLE_NAME, ORDINAL_POSITION LIMIT 1000', (source.settings['schema'], *names),
    )
    tables = {}
    for row in rows:
        tables.setdefault(row['table_name'], {})[row['column_name']] = row['column_type']
    return tables


def markdown_cell(value):
    translation = str.maketrans({char: f'&#{ord(char)};' for char in '|<>[]*_\x60~:@!'})
    return str('' if value is None else value).replace('\r', ' ').replace('\n', ' ')[:500].translate(translation)


def _markdown(rows, columns):
    return '\n'.join(['| ' + ' | '.join(map(markdown_cell, columns)) + ' |',
                      '| ' + ' | '.join('---' for _ in columns) + ' |',
                      *['| ' + ' | '.join(markdown_cell(row.get(column)) for column in columns) + ' |' for row in rows]])


async def answer_business_question(question, stats, *, source_id, user, expected_version, result_tables=None, application=None, namecode=None):
    async with business_mysql(source_id, user=user, purpose='nl2sql', application=application) as (client, source):
        if source.version != expected_version:
            raise ValueError('数据源在查询前已更新，请重新发起查询')
        stats.update(data_source_id=source.id, data_source_version=source.version, mode='agent_nl2sql')
        tables = await _schema(client, source, question)
        if not tables:
            clarification = '请指定当前数据源中要查询的业务表。'
            stats.update(status='ok', topic_status='clarify', topic_prompt=clarification)
            return clarification
        model = await call_service(get_llm_client, role='nl2sql')
        response = await model.achat(messages=[
            {'role': 'system', 'content': await aget_query_retrieval_prompt('nl2sql_plan')},
            {'role': 'user', 'content': json.dumps({'tables': tables, 'question': question}, ensure_ascii=False)},
        ], stream=False, use_cache=False, namecode=namecode, temperature=0)
        if not response.get('success'):
            raise ValueError('NL2SQL 模型暂不可用')
        raw = response['data']['choices'][0]['message']['content'].strip()
        if raw.startswith('```') and raw.endswith('```'):
            raw = raw.split('\n', 1)[1].rsplit('```', 1)[0]
        plan = json.loads(raw)
        if not isinstance(plan, dict):
            raise ValueError('模型未返回有效的查询计划')
        clarification = plan.get('clarification')
        if isinstance(clarification, str) and clarification.strip():
            clarification = clarification.strip()[:1000]
            stats.update(status='ok', topic_status='clarify', topic_prompt=clarification)
            return clarification
        params = plan.get('params', [])
        if not isinstance(params, list) or any(type(value) not in (str, int, float, bool, type(None)) for value in params):
            raise ValueError('模型未返回有效的查询参数')
        rows, columns, truncated = await query_rows(client, source, plan.get('sql'), params)
        stats.update(status='ok', has_data=bool(rows), verified_empty=not rows)
        if not rows:
            return '已查询所选数据源，未返回符合条件的记录。'
        heading = f'查询结果（{len(rows)} 行{"，已截断" if truncated else ""}）'
        markdown = _markdown(rows, columns)
        if result_tables is not None:
            result_tables.append({'_heading': heading, '_markdown': markdown, 'title': heading, 'columns': columns,
                                  'rows': [[row.get(column) for column in columns] for row in rows], 'truncated': truncated})
        return f'{heading}\n\n{markdown}'

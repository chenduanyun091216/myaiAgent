"""Adapt workbench metadata to XiYan M-Schema and Vanna's non-agent prompt flow.

Prompt assembly adapted from VannaBase.get_sql_prompt, v0.7.9 commit
4da8dea0ce14a0d1db5a0692a7921d873be91c5f (MIT).
Changes: schema remains complete, no intermediate SQL, no automatic execution,
bounded optional examples, and the workbench's existing SQL safety instructions.
See docs/third-party/Vanna-LICENSE.txt and MSchema-LICENSE.txt.
"""
import json
import re

from models.database_workbench.vendor.mschema import MSchema


def _description(value):
    return re.sub(r'[\x00-\x1f\x7f]+', ' ', str(value or '')).strip()[:500]


def _identifier(value):
    name = str(value or '')
    if not name or re.search(r'[\x00-\x1f\x7f]', name):
        raise ValueError('数据库对象或字段名称包含不支持的控制字符')
    return name


def render_mschema(database, objects, value_samples=None):
    """Reuse the upstream serializer; never connect to or sample a database here."""
    schema = MSchema(db_id=database)
    samples = value_samples or {}
    names = {item['name'] for item in objects}
    constraints = []
    for item in objects:
        name = _identifier(item['name'])
        schema.add_table(name, comment=_description(item.get('comment')))
        primary = {column for key in item.get('unique_keys') or [] if key.get('primary') for column in key.get('columns') or []}
        for field in item.get('columns') or []:
            column = _identifier(field['name'])
            description = _description(field.get('comment'))
            if not field.get('nullable', True):
                description = (description + '; NOT NULL').lstrip('; ')
            # Keep all approved values, including 64-character strings. Upstream
            # example rendering intentionally drops long/email values, so evidence
            # is carried separately rather than silently disappearing.
            values = samples.get(name, {}).get(column)
            if values:
                constraints.append(f'{name}.{column} 取值依据（抽样不代表完整枚举）: ' + json.dumps(values, ensure_ascii=False))
            schema.add_field(name, column, field_type=_description(field.get('type')), primary_key=column in primary, comment=description)
        for key in item.get('unique_keys') or []:
            if not key.get('primary') or len(key.get('columns') or []) > 1:
                constraints.append(('PRIMARY KEY ' if key.get('primary') else 'UNIQUE ') + name + '(' + ', '.join(_identifier(value) for value in key.get('columns') or []) + ')')
        for foreign in item.get('foreign_keys') or []:
            target = foreign.get('referenced_table')
            if target not in names:
                continue
            if len(foreign.get('columns') or []) > 1:
                constraints.append('FOREIGN KEY ' + name + '(' + ', '.join(_identifier(value) for value in foreign['columns']) + ') REFERENCES ' + target + '(' + ', '.join(_identifier(value) for value in foreign.get('referenced_columns') or []) + ')')
            for column, reference in zip(foreign.get('columns') or [], foreign.get('referenced_columns') or []):
                schema.add_foreign_key(name, _identifier(column), None, target, _identifier(reference))
    result = schema.to_mschema(example_num=0, show_type_detail=True)
    if constraints:
        result += '\n【Constraints / Value evidence】\n' + '\n'.join(constraints)
    return result


def build_sql_messages(instructions, question, schema, examples=()):
    """Vanna 0.x system/schema → example pairs → user question, one model call."""
    # Never silently omit tables as Vanna's approximate token budget can do.
    # Large schemas require narrower retrieval, not incomplete column definitions.
    if len(instructions) + len(schema) + len(question) > 32000:
        raise ValueError('候选表结构过大，请指定当前表或补充更明确的表名')
    messages = [{'role': 'system', 'content': instructions + '\n【Schema / M-Schema】\n' + schema}]
    used = sum(len(item['content']) for item in messages) + len(question)
    if used > 32000:
        raise ValueError('候选表结构过大，请指定当前表或补充更明确的表名')
    for example in list(examples)[:3]:
        size = len(example['question']) + len(example['sql'])
        if size > 4000 or used + size > 32000:
            continue
        messages.extend([
            {'role': 'user', 'content': example['question']},
            {'role': 'assistant', 'content': example['sql']},
        ])
        used += size
    messages.append({'role': 'user', 'content': question})
    return messages

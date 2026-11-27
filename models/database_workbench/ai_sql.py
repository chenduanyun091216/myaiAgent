"""Generate-only SQL using XiYan M-Schema, Vanna prompts and SQLGlot checks."""
import json
import logging
import re
import time
from contextlib import contextmanager

from langchain_core.prompts import PromptTemplate
from sqlglot import exp, parse
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.scope import Scope, traverse_scope

from client.llm_client import get_llm_client
from config import config
from models.database_workbench.ai_sql_context import build_sql_messages, render_mschema
from models.database_workbench.ai_sql_draft_cache import AiSqlDraftCache
from models.database_workbench.ai_sql_examples import load_examples
from models.database_workbench.ai_sql_index import AiSqlIndexError, AiSqlSchemaIndex, _schema_fingerprint
from models.database_workbench.ai_sql_prompts import DEFAULT_AI_SQL_PROMPTS
from models.database_workbench.ai_sql_rules import plan_simple_sql
from models.database_workbench.ai_sql_values import AiSqlValueSampler, validate_sampled_values
from models.database_workbench.service import DatabaseWorkbenchError, DatabaseWorkbenchService


logger = logging.getLogger(__name__)


@contextmanager
def _measure_stage(timings, name):
    started = time.perf_counter()
    try:
        yield
    finally:
        timings[name] = round((time.perf_counter() - started) * 1000, 2)


class AiSqlError(ValueError):
    """A request cannot be answered safely with the current schema context."""


def _request_sql(client, messages, log_prompts=False):
    if log_prompts:
        logger.info(
            'AI SQL model request prompt_chars=%d messages=\n%s',
            sum(len(item['content']) for item in messages),
            json.dumps(messages, ensure_ascii=False, indent=2),
        )
    response = client.chat(
        messages=messages, stream=False, use_cache=False, temperature=0, top_p=1,
        namecode='database_workbench_ai_sql',
    )
    if not response or not response.get('success'):
        raise AiSqlError('本地大模型暂不可用，请稍后重试')
    choices = (response.get('data') or {}).get('choices') or []
    content = ((choices[0].get('message') or {}).get('content') if choices else '')
    if not isinstance(content, str) or not content.strip():
        raise AiSqlError('本地大模型未返回 SQL，请补充问题后重试')
    return content.strip()


def _sql_prompt(database, prompt=None):
    if database not in DEFAULT_AI_SQL_PROMPTS:
        raise ValueError('SQL AI 仅支持 MySQL 提示词')
    return PromptTemplate.from_template(prompt or DEFAULT_AI_SQL_PROMPTS[database])


def _clean_sql(value):
    text = str(value or '').strip()
    match = re.fullmatch(r'```(?:sql)?\s*([\s\S]*?)\s*```', text, flags=re.IGNORECASE)
    if match:
        return match.group(1).strip()
    blocks = list(re.finditer(r'```(?:sql)?\s*([\s\S]*?)\s*```', text, re.I))
    if len(blocks) == 1:
        block = blocks[0]
        before, after = text[:block.start()], text[block.end():]
        try:
            # Only surrounding comments may be moved alongside the SQL. Never
            # discard another statement merely because it sits outside a fence.
            if not any(statement is not None for part in (before, after) for statement in parse(part)):
                return '\n'.join((before.strip(), block.group(1).strip(), after.strip())).strip()
        except SqlglotError:
            pass
    return text


def _clarification_only(sql, database):
    if re.match(r'^\s*(?:请确认|请补充|需要确认|请提供|请明确|please clarify|could you clarify)', sql, re.I) and not re.search(r'^\s*(?:SELECT|WITH)\b', sql, re.I | re.M):
        return sql.strip()
    if not re.match(r'^\s*(?:--|/\*)\s*(?:CLARIFICATION|澄清)\s*[:：]?', sql, re.I):
        return None
    try:
        if any(statement is not None for statement in parse(sql, read=database)):
            return None
    except SqlglotError:
        return None
    return re.sub(r'^\s*(?:--|/\*)\s*(?:CLARIFICATION|澄清)\s*[:：]?\s*', '', sql, flags=re.I).removesuffix('*/').strip() or '统计口径未明确，已按当前上下文推断'


def _identifier_matches(name, candidates, quoted=False):
    value = str(name or '')
    if value in candidates:
        return value
    if quoted:
        return None
    folded = value.casefold()
    matches = [candidate for candidate in candidates if candidate.casefold() == folded]
    return matches[0] if len(matches) == 1 else None


def _validate_declared_joins(scopes, object_map):
    object_names = [item['name'] for item in object_map.values()]
    for scope in scopes:
        sources = scope.selected_sources
        joins = scope.expression.args.get('joins') or []
        if len(sources) > 1 and len(joins) != len(sources) - 1:
            raise AiSqlError('不允许未声明关联条件的多表查询')
        for join in joins:
            if join.args.get('side') or join.args.get('kind') not in (None, '', 'INNER') or join.args.get('cross'):
                raise AiSqlError('仅支持基于已声明外键的内连接')
            on = join.args.get('on')
            if on is None or any(isinstance(node, exp.Or) for node in on.walk()):
                raise AiSqlError('关联条件必须明确且不能使用 OR')
            right_alias = str(getattr(join.this, 'alias_or_name', '') or '').casefold()
            if not right_alias or right_alias not in sources:
                raise AiSqlError('无法确认关联表别名')
            right_source = sources[right_alias][1]
            if not isinstance(right_source, exp.Table):
                raise AiSqlError('关联子查询或 CTE 需要先补充明确的关系定义')
            right_name = _identifier_matches(
                right_source.name, object_names,
                quoted=bool(right_source.this.args.get('quoted')) if isinstance(right_source.this, exp.Identifier) else False,
            )
            if right_name is None:
                raise AiSqlError(f'引用了未确认的关联表：{right_source.name}')

            actual_pairs = set()
            for equality in on.find_all(exp.EQ):
                left, right = equality.this, equality.expression
                if not isinstance(left, exp.Column) or not isinstance(right, exp.Column):
                    continue
                left_alias, right_alias_name = str(left.table or '').casefold(), str(right.table or '').casefold()
                if left_alias and right_alias_name:
                    actual_pairs.add(tuple(sorted((
                        (left_alias, left.name.casefold()),
                        (right_alias_name, right.name.casefold()),
                    ))))
            if not actual_pairs:
                raise AiSqlError('关联条件必须使用明确的字段等值关系')

            matching_relations = []
            for left_alias, (_node, left_source) in sources.items():
                if left_alias == right_alias or not isinstance(left_source, exp.Table):
                    continue
                left_name = _identifier_matches(
                    left_source.name, object_names,
                    quoted=bool(left_source.this.args.get('quoted')) if isinstance(left_source.this, exp.Identifier) else False,
                )
                if left_name is None:
                    continue
                left_object = object_map[left_name.casefold()]
                right_object = object_map[right_name.casefold()]

                def references_unique_key(target, columns):
                    expected = tuple(str(value).casefold() for value in columns)
                    return any(
                        tuple(str(value).casefold() for value in key.get('columns') or []) == expected
                        for key in target.get('unique_keys') or []
                    )

                for owner, target, owner_alias, target_alias in (
                    (left_object, right_object, left_alias, right_alias),
                    (right_object, left_object, right_alias, left_alias),
                ):
                    for foreign in owner.get('foreign_keys') or []:
                        if str(foreign.get('referenced_table') or '').casefold() != target['name'].casefold():
                            continue
                        columns = foreign.get('columns') or []
                        referenced_columns = foreign.get('referenced_columns') or []
                        if not references_unique_key(target, referenced_columns):
                            continue
                        expected_pairs = {
                            tuple(sorted(((owner_alias, str(column).casefold()), (target_alias, str(reference).casefold()))))
                            for column, reference in zip(columns, referenced_columns)
                        }
                        if expected_pairs and expected_pairs.issubset(actual_pairs):
                            matching_relations.append(foreign.get('name'))
            if len(matching_relations) != 1:
                raise AiSqlError('未找到唯一的已声明外键关联，请补充关联口径')


def _validate_read_sql(database, sql, objects, warnings=None):
    def uncertain(message):
        if warnings is None:
            raise AiSqlError(message)
        warnings.append(message)
    try:
        statements = [statement for statement in parse(sql, read=database) if statement is not None]
    except SqlglotError as exc:
        raise AiSqlError('生成结果无法按目标数据库方言解析') from exc
    if len(statements) != 1:
        raise AiSqlError('生成结果必须恰好包含一条 SQL')
    root = statements[0]
    if not isinstance(root, exp.Select):
        raise AiSqlError('只允许生成 SELECT 查询')

    object_map = {str(item['name']).casefold(): item for item in objects}
    referenced_tables = set()

    def source_columns(source):
        if not isinstance(source, Scope) or not isinstance(source.expression, exp.Select):
            raise AiSqlError('无法确认子查询或 CTE 的输出字段')
        names = set()
        for projection in source.expression.expressions:
            if projection.is_star:
                raise AiSqlError('CTE 和子查询必须明确列出字段，不能使用 *')
            name = projection.alias_or_name
            if not name:
                raise AiSqlError('CTE 和子查询字段必须有可确认的名称')
            names.add(name.casefold())
        return names

    scopes = list(traverse_scope(root))
    for cte in root.find_all(exp.CTE):
        if not isinstance(cte.this, exp.Select):
            raise AiSqlError('CTE 只能包含只读 SELECT')
        if any(projection.is_star for projection in cte.this.expressions):
            raise AiSqlError('CTE 必须明确列出字段，不能使用 *')
    for scope in scopes:
        for _alias, (_node, source) in scope.selected_sources.items():
            if isinstance(source, Scope):
                source_columns(source)
                continue
            if not isinstance(source, exp.Table) or not isinstance(source.this, exp.Identifier):
                raise AiSqlError('只支持基于当前连接表或视图的查询')
            if source.db or source.catalog:
                raise AiSqlError('只支持当前连接默认 schema 中的表和视图')
            name = source.name
            quoted = bool(source.this.args.get('quoted'))
            object_name = _identifier_matches(name, [item['name'] for item in objects], quoted=quoted)
            if object_name is None:
                raise AiSqlError(f'引用了未确认的表：{name}')
            item = object_map[object_name.casefold()]
            if item.get('type') not in {'TABLE', 'BASE TABLE', 'VIEW'}:
                raise AiSqlError(f'不支持引用对象：{name}')
            referenced_tables.add(object_name)

    blocked_functions = {
        'BENCHMARK', 'LOAD_FILE', 'SLEEP', 'GET_LOCK', 'RELEASE_LOCK', 'INTO_OUTFILE', 'INTO_DUMPFILE',
        'UTL_FILE', 'DBMS_SQL', 'DBMS_LOCK', 'DBMS_SCHEDULER', 'DBMS_PIPE',
    }
    for node in root.walk():
        if isinstance(node, exp.Select):
            if node.args.get('into') or node.args.get('locks'):
                raise AiSqlError('不允许 SELECT INTO 或锁定读取')
        if isinstance(node, (exp.DML, exp.DDL, exp.Command, exp.Into)):
            raise AiSqlError('只允许只读 SELECT 查询')
        if isinstance(node, exp.Func):
            function_name = (node.name if isinstance(node, exp.Anonymous) else node.sql_name()).upper()
            if function_name in blocked_functions:
                raise AiSqlError(f'不允许调用可能产生副作用的函数：{function_name}')
        if isinstance(node, exp.Dot) and isinstance(node.expression, exp.Anonymous):
            raise AiSqlError('不允许调用数据库包中的函数或过程')

    for scope in scopes:
        for column in scope.columns:
            if isinstance(column.this, exp.Star) or column.name == '*':
                continue
            column_name = column.name
            qualifier = str(column.table or '').casefold()
            if qualifier:
                source = scope.sources.get(qualifier)
                if source is None:
                    uncertain(f'字段引用了未知表别名：{column.table}')
                    continue
                if isinstance(source, Scope):
                    available = source_columns(source)
                    if column_name.casefold() not in available:
                        uncertain(f'CTE 或子查询中不存在字段：{column_name}')
                    continue
                if not isinstance(source, exp.Table):
                    raise AiSqlError(f'无法确认字段所属对象：{column_name}')
                object_name = _identifier_matches(
                    source.name,
                    [item['name'] for item in objects],
                    quoted=bool(source.this.args.get('quoted')) if isinstance(source.this, exp.Identifier) else False,
                )
                if object_name is None:
                    raise AiSqlError(f'引用了未确认的表：{source.name}')
                available = object_map[object_name.casefold()].get('columns') or []
                quoted = bool(column.this.args.get('quoted')) if isinstance(column.this, exp.Identifier) else False
                if _identifier_matches(column_name, [item['name'] for item in available], quoted=quoted) is None:
                    uncertain(f'表 {object_name} 中不存在字段：{column_name}')
                continue

            possible_sources = []
            has_subquery_source = False
            for _alias, (_node, source) in scope.selected_sources.items():
                if isinstance(source, Scope):
                    has_subquery_source = True
                    available_names = source_columns(source)
                elif isinstance(source, exp.Table):
                    object_name = _identifier_matches(
                        source.name,
                        [item['name'] for item in objects],
                        quoted=bool(source.this.args.get('quoted')) if isinstance(source.this, exp.Identifier) else False,
                    )
                    available_names = {
                        item['name'].casefold() for item in object_map[object_name.casefold()].get('columns') or []
                    } if object_name else set()
                else:
                    continue
                if column_name.casefold() in available_names:
                    possible_sources.append(source)
            if len(possible_sources) > 1:
                uncertain(f'字段 {column_name} 在多张表中重名，请补充表名')
            if not possible_sources and scope.selected_sources:
                if has_subquery_source:
                    uncertain(f'CTE 或子查询中不存在字段：{column_name}')
                else:
                    uncertain(f'引用了未确认的字段：{column_name}')

    try:
        _validate_declared_joins(scopes, object_map)
    except AiSqlError as exc:
        uncertain(str(exc))

    return {
        'sql': root.sql(dialect=database),
        'tables': sorted(referenced_tables, key=str.casefold),
        'columns': sorted({column.name for column in root.find_all(exp.Column) if column.name}, key=str.casefold),
    }


class AiSqlService:
    def __init__(self, source=None, index=None, llm_client_provider=None, value_sampler=None, draft_cache=None):
        self.source = source or DatabaseWorkbenchService()
        self.index = index or AiSqlSchemaIndex(self.source.ai_sql_schema)
        self.llm_client_provider = llm_client_provider or get_llm_client
        self.value_sampler = value_sampler or AiSqlValueSampler(self.source)
        self.draft_cache = draft_cache or (AiSqlDraftCache(self.index._redis) if isinstance(self.index, AiSqlSchemaIndex) else None)

    def _app_config(self):
        from models.manager.config import get_app_config
        return get_app_config()

    def _examples(self, database, question):
        return load_examples(config.DATABASE_WORKBENCH_AI_SQL_EXAMPLES_FILE, database, question)

    def _request_sql(self, client, messages, log_prompts=False):
        return _request_sql(client, messages, log_prompts)

    def generate(self, database, question, context_table=None):
        timings = {}
        started = time.perf_counter()
        try:
            return self._generate(database, question, timings, context_table)
        finally:
            timings['total_ms'] = round((time.perf_counter() - started) * 1000, 2)
            logger.info('AI SQL performance metrics=%s', json.dumps(timings, ensure_ascii=False))

    def _generate(self, database, question, timings, context_table=None):
        database = DatabaseWorkbenchService._database(database)
        question = str(question or '').strip()
        if not question:
            raise AiSqlError('请输入要生成 SQL 的问题')
        if len(question) > 2000:
            raise AiSqlError('问题不能超过 2000 个字符')
        try:
            with _measure_stage(timings, 'index_retrieve_ms'):
                retrieved = self.index.retrieve(database, question, context_table=context_table) if context_table else self.index.retrieve(database, question)
        except AiSqlIndexError as exc:
            raise AiSqlError(str(exc)) from exc
        objects = retrieved['schema'].get('objects') or []
        if not objects:
            raise AiSqlError('未检索到可用表结构，请补充表名或业务含义')

        warnings = list(retrieved.get('warnings') or [])
        timings['candidate_tables'] = len(objects)
        with _measure_stage(timings, 'rule_plan_ms'):
            raw_sql = plan_simple_sql(database, question, objects, context_table=retrieved.get('context_table'))
        value_samples = {}
        generation_path = 'nql_adapted_rules'
        examples = []
        cache_version = retrieved['index_version']
        if raw_sql is None:
            app_config = self._app_config()
            prompt_overrides = app_config.get('database_workbench_ai_sql_prompts') or {}
            sql_prompt = prompt_overrides.get(database) or DEFAULT_AI_SQL_PROMPTS[database]
            with _measure_stage(timings, 'enum_values_ms'):
                try:
                    value_samples = self.value_sampler.sample(database, question, objects)
                except Exception:
                    warnings.append('枚举取值暂不可用，条件值依据现有注释和问题推断，请运行前确认')
            with _measure_stage(timings, 'examples_ms'):
                try:
                    candidates = self._examples(database, question)
                except ValueError:
                    candidates = []
                    warnings.append('审核示例配置暂不可用，已按当前结构生成草稿')
                for example in candidates:
                    try:
                        _validate_read_sql(database, example['sql'], objects)
                        validate_sampled_values(database, example['sql'], example['question'], objects, value_samples)
                    except ValueError:
                        continue
                    examples.append(example)
            timings['example_count'] = len(examples)
            cache_version = _schema_fingerprint({
                'index': retrieved['index_version'], 'values': value_samples, 'examples': examples,
                'prompt': sql_prompt,
            })
            with _measure_stage(timings, 'draft_cache_ms'):
                raw_sql = self.draft_cache.get(database, cache_version, question, context_table) if self.draft_cache else None
                if raw_sql is not None:
                    try:
                        _validate_read_sql(database, raw_sql, objects)
                    except ValueError:
                        raw_sql = None
        if raw_sql is None:
            with _measure_stage(timings, 'model_prepare_ms'):
                try:
                    schema = render_mschema(database, objects, value_samples)
                    messages = build_sql_messages(
                        _sql_prompt(database, sql_prompt).format(top_k=100),
                        question, schema, examples,
                    )
                except ValueError as exc:
                    raise AiSqlError(str(exc)) from exc
                client = self.llm_client_provider()
            with _measure_stage(timings, 'model_chain_ms'):
                raw_sql = _clean_sql(self._request_sql(
                    client, messages, log_prompts=app_config.get('database_workbench_ai_sql_log_prompts') is True,
                ))
            generation_path = 'vanna_mschema'
        elif 'draft_cache_ms' in timings:
            generation_path = 'validated_draft_cache'
        timings['generation_path'] = generation_path
        # Older models may still return a clarification despite the draft-first
        # instructions. Retry once with that uncertainty carried into the script.
        clarification = _clarification_only(raw_sql, database)
        if clarification:
            warnings.append(clarification)
            messages.extend([
                {'role': 'assistant', 'content': raw_sql},
                {'role': 'user', 'content': '请按最合理的理解先生成只读 SELECT 草稿，只使用已提供的结构；将不确定项写成 SQL 上方的 -- 注意：注释，不要仅返回问题。'},
            ])
            with _measure_stage(timings, 'model_draft_retry_ms'):
                raw_sql = _clean_sql(self._request_sql(
                    client, messages, log_prompts=app_config.get('database_workbench_ai_sql_log_prompts') is True,
                ))
            if _clarification_only(raw_sql, database):
                raise AiSqlError('模型未能生成 SQL 草稿，请重试')
        if not raw_sql:
            raise AiSqlError('本地大模型未返回 SQL，请重试')
        try:
            with _measure_stage(timings, 'validation_ms'):
                checked = _validate_read_sql(database, raw_sql, objects, warnings=warnings)
                try:
                    validate_sampled_values(database, checked['sql'], question, objects, value_samples)
                except ValueError as exc:
                    warnings.append(str(exc))
        except ValueError as exc:
            raise AiSqlError(str(exc)) from exc
        try:
            with _measure_stage(timings, 'final_version_check_ms'):
                self.index.assert_current(database, retrieved['index_version'])
        except AiSqlIndexError:
            warnings.append('生成期间数据库结构状态已变化，脚本依据生成时结构，请运行前确认表和字段')
        tree = parse(checked['sql'], read=database)[0]
        for node in tree.walk():
            for note in node.comments or []:
                match = re.match(r'\s*(?:注意|假设|可能的问题|可能问题|WARNING|ASSUMPTION|CLARIFICATION|澄清|待确认)\s*[:：]\s*(.*)', note, re.I | re.S)
                if match:
                    warnings.append(match.group(1))
                elif node is tree:
                    warnings.append(note)
        warnings = list(dict.fromkeys(re.sub(r'[\x00-\x1f\x7f]+', ' ', str(note)).strip()[:500] for note in warnings if str(note).strip()))[:12]
        formatted = tree.sql(dialect=database, pretty=True, comments=False)
        if self.draft_cache and not warnings and generation_path == 'vanna_mschema':
            self.draft_cache.put(database, cache_version, question, context_table, checked['sql'])
        comment = '\n'.join('-- ' + re.sub(r'[\x00-\x1f\x7f]', ' ', line) for line in question.splitlines())
        if warnings:
            comment += '\n' + '\n'.join('-- 注意：' + note for note in warnings)
        return {
            'database': database,
            'sql': f'{comment}\n{formatted.rstrip(";")};',
            'generation_path': generation_path,
            'clarification': None,
            'tables': checked['tables'],
            'columns': checked['columns'],
            'index_version': retrieved['index_version'],
            'metadata_updated_at': retrieved['updated_at'],
            'warnings': warnings,
            'validation': {'valid': not warnings, 'read_only': True, 'message': '已生成带不确定项注释的只读草稿，请确认后运行' if warnings else '只读结构检查通过；业务口径仍需人工确认'},
            'can_insert': True,
        }

"""Add missing ORM columns and resume columns staged by this migration."""
import logging
import re

from sqlalchemy import DefaultClause, MetaData, Table, inspect, literal, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.schema import CreateColumn, DDLElement

logger = logging.getLogger(__name__)
_BACKFILL_COMMENT = 'myai:pending-text-default-backfill:v1'


class AddColumn(DDLElement):
    def __init__(self, table, column):
        self.table = table
        self.column = column


@compiles(AddColumn)
def _compile_add_column(element, compiler, **kwargs):
    column = compiler.process(CreateColumn(element.column))
    return f'ALTER TABLE {compiler.preparer.format_table(element.table)} ADD COLUMN {column}'


class ModifyColumn(AddColumn):
    pass


@compiles(ModifyColumn, 'mysql')
def _compile_modify_column(element, compiler, **kwargs):
    column = compiler.process(CreateColumn(element.column))
    return f'ALTER TABLE {compiler.preparer.format_table(element.table)} MODIFY COLUMN {column}'


def _finish_backfill(engine, table, column, ddl_table, final):
    # Commit each batch independently: MySQL DDL commits implicitly. The staging
    # comment is the restart marker; never reinterpret a pre-existing nullable column.
    batch = update(table).where(column.is_(None)).values({column: column.default.arg}).with_dialect_options(mysql_limit=1000)
    while True:
        with engine.begin() as connection:
            changed = connection.execute(batch).rowcount
        if not changed:
            break
    with engine.begin() as connection:
        if connection.execute(select(literal(1)).where(column.is_(None)).limit(1)).scalar() is not None:
            raise RuntimeError(f'历史值回填未完成：{table.fullname}.{column.name}')
        connection.execute(ModifyColumn(ddl_table, final))


def ensure_missing_columns(engine, metadata):
    # Preflight every existing table before running any additive DDL.
    pending, blocked = [], []
    inspector = inspect(engine)
    for table in metadata.sorted_tables:
        if not inspector.has_table(table.name, schema=table.schema):
            continue  # create_all owns new tables.
        actual = {column['name']: column for column in inspector.get_columns(table.name, schema=table.schema)}
        missing = [column for column in table.columns if column.name not in actual
                   or actual[column.name].get('comment') == _BACKFILL_COMMENT]
        if not missing:
            continue
        with engine.connect() as connection:
            populated = connection.execute(select(literal(1)).select_from(table).limit(1)).first() is not None
        for column in missing:
            reason = None
            resumed = column.name in actual
            if column.primary_key or column.unique or column.foreign_keys or column.computed or column.identity:
                reason = '涉及主键、唯一约束、外键或生成列，需要显式迁移'
            scalar_default = column.default is not None and column.default.is_scalar and column.default.arg is not None
            mysql_lob = engine.dialect.name == 'mysql' and re.match(
                r'^(?:TINY|MEDIUM|LONG)?(?:TEXT|BLOB)\b', column.type.compile(dialect=engine.dialect), re.I,
            )
            backfill = mysql_lob and not column.nullable and scalar_default and column.server_default is None
            if mysql_lob and column.server_default is not None:
                reason = 'MySQL TEXT/BLOB 服务端默认值需要显式迁移'
            if resumed and (not backfill or not actual[column.name].get('nullable')):
                reason = '未完成的回填与当前字段定义不一致，需要显式迁移'
            if populated and not column.nullable and column.server_default is None and not scalar_default:
                reason = '已有数据，必填字段没有可用默认值，无法确定历史值'
            if reason:
                blocked.append(f'{table.fullname}.{column.name}: {reason}')
                continue
            # Python scalar defaults are explicit historical values, unlike callables.
            copy = column._copy()
            if not mysql_lob and copy.server_default is None and scalar_default:
                copy.server_default = DefaultClause(literal(column.default.arg, type_=column.type))
            ddl_table = Table(table.name, MetaData(), copy, schema=table.schema)
            staged = copy
            if backfill:
                staged = copy._copy()
                staged.nullable = True
                staged.comment = _BACKFILL_COMMENT
            pending.append((table, column, None if resumed else AddColumn(ddl_table, staged), ddl_table, copy if backfill else None))
    if blocked:
        raise RuntimeError('数据库缺失字段无法自动补齐，请先显式迁移：' + '; '.join(blocked))
    for table, column, ddl, ddl_table, final in pending:
        name = column.name
        try:
            if ddl is not None:
                with engine.begin() as connection:
                    connection.execute(ddl)
            if final is not None:
                _finish_backfill(engine, table, column, ddl_table, final)
        except SQLAlchemyError as exc:
            # Normally serialized by schema_initialization_lock; tolerate a concurrent ADD.
            duplicate = engine.dialect.name == 'mysql' and getattr(exc.orig, 'args', (None,))[0] == 1060
            actual = {c['name'] for c in inspect(engine).get_columns(table.name, schema=table.schema)}
            if not duplicate or final is not None or name not in actual:
                raise RuntimeError(f'自动补齐字段失败：{table.fullname}.{name}，请检查 ALTER 权限和数据库迁移条件') from exc
        logger.info('数据库字段已补齐: %s.%s', table.fullname, name)

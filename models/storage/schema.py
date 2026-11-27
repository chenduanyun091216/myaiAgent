"""Targeted, additive repair for the runtime configuration schema."""
from sqlalchemy import inspect
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.schema import CreateColumn, DDLElement


class AddRuntimeRevision(DDLElement):
    pass


@compiles(AddRuntimeRevision)
def _compile_runtime_revision(_element, compiler, **_kwargs):
    from models.manager.settings import RuntimeSetting
    table = RuntimeSetting.__table__
    column = compiler.process(CreateColumn(table.c.revision))
    return f'ALTER TABLE {compiler.preparer.format_table(table)} ADD COLUMN {column}'


def ensure_runtime_revision(engine):
    from models.manager.settings import RuntimeSetting
    table_name = RuntimeSetting.__tablename__
    if 'revision' in {column['name'] for column in inspect(engine).get_columns(table_name)}:
        return
    try:
        with engine.begin() as connection:
            connection.execute(AddRuntimeRevision())
    except OperationalError as exc:
        # Another worker may have added the column after our inspection.
        if getattr(exc.orig, 'args', (None,))[0] != 1060:
            raise
        if 'revision' not in {column['name'] for column in inspect(engine).get_columns(table_name)}:
            raise


class AddVectorDocumentPrimaryKey(DDLElement):
    pass


class AddTemplateUpdatedBy(DDLElement):
    pass


@compiles(AddTemplateUpdatedBy)
def _compile_template_updated_by(_element, compiler, **_kwargs):
    from models.llm.entities import PromptTemplate
    table = PromptTemplate.__table__
    column = compiler.process(CreateColumn(table.c.updated_by))
    return f'ALTER TABLE {compiler.preparer.format_table(table)} ADD COLUMN {column}'


def ensure_template_updated_by(engine):
    from models.llm.entities import PromptTemplate
    table_name = PromptTemplate.__tablename__
    if 'updated_by' in {column['name'] for column in inspect(engine).get_columns(table_name)}:
        return
    try:
        with engine.begin() as connection:
            connection.execute(AddTemplateUpdatedBy())
    except OperationalError as exc:
        if getattr(exc.orig, 'args', (None,))[0] != 1060:
            raise
        if 'updated_by' not in {column['name'] for column in inspect(engine).get_columns(table_name)}:
            raise


@compiles(AddVectorDocumentPrimaryKey)
def _compile_vector_document_primary_key(_element, compiler, **_kwargs):
    from models.vector.entities import VectorDocument
    table = VectorDocument.__table__
    return f'ALTER TABLE {compiler.preparer.format_table(table)} ADD PRIMARY KEY ({compiler.preparer.quote(table.c.id.name)})'


def ensure_vector_document_primary_key(engine):
    from sqlalchemy import func, literal, select
    from models.vector.entities import VectorDocument
    table = VectorDocument.__table__
    actual = inspect(engine).get_pk_constraint(table.name).get('constrained_columns') or []
    if actual == ['id']:
        return
    if actual:
        raise RuntimeError(f'{table.name} 已有不同主键，拒绝自动替换: {actual}')
    with engine.connect() as connection:
        null_id = connection.scalar(select(literal(1)).select_from(table).where(table.c.id.is_(None)).limit(1))
        duplicate_id = connection.scalar(
            select(table.c.id).group_by(table.c.id).having(func.count() > 1).limit(1)
        )
    if null_id is not None or duplicate_id is not None:
        raise RuntimeError(f'{table.name}.id 存在空值或重复值，无法设置主键')
    try:
        with engine.begin() as connection:
            connection.execute(AddVectorDocumentPrimaryKey())
    except OperationalError as exc:
        # Concurrent workers may complete the same additive DDL at startup.
        if getattr(exc.orig, 'args', (None,))[0] not in (1060, 1068):
            raise
        if (inspect(engine).get_pk_constraint(table.name).get('constrained_columns') or []) != ['id']:
            raise

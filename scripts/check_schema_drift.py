"""Report system schema differences using metadata queries only."""
import json
from pathlib import Path
import re
import sys

from sqlalchemy import UniqueConstraint, inspect

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _column_type(column_type, dialect):
    sql = ' '.join(column_type.compile(dialect=dialect).upper().split())
    if dialect.name == 'mysql':
        if sql in {'BOOL', 'BOOLEAN', 'TINYINT(1)'}:
            return 'BOOL'
        # MySQL 5.7 reports integer display widths; they do not constrain values.
        sql = re.sub(r'^(TINYINT|SMALLINT|MEDIUMINT|INT|INTEGER|BIGINT)\(\d+\)', r'\1', sql)
        sql = re.sub(r'^INTEGER\b', 'INT', sql)
    return sql


def _index_matches(model, reflected):
    columns = tuple(model.columns.keys())
    if tuple(reflected.get('column_names') or ()) != columns or bool(reflected.get('unique')) != model.unique:
        return False
    options = reflected.get('dialect_options') or {}
    return (model.dialect_options['mysql'].get('length') or {}) == (options.get('mysql_length') or {})


def schema_differences(connection, metadata):
    inspector = inspect(connection)
    dialect = connection.dialect
    for table in metadata.sorted_tables:
        table_ref = {'schema': table.schema}
        if not inspector.has_table(table.name, **table_ref):
            yield {'table': table.fullname, 'kind': 'missing_table'}
            continue
        actual_columns = {column['name']: column for column in inspector.get_columns(table.name, **table_ref)}
        for column in table.columns:
            actual = actual_columns.get(column.name)
            if actual is None:
                yield {'table': table.fullname, 'kind': 'missing_column', 'column': column.name}
                continue
            expected_type = _column_type(column.type, dialect)
            actual_type = _column_type(actual['type'], dialect)
            if actual_type != expected_type:
                yield {'table': table.fullname, 'kind': 'column_type', 'column': column.name,
                       'expected': expected_type, 'actual': actual_type}
            if actual.get('nullable') != column.nullable:
                yield {'table': table.fullname, 'kind': 'column_nullability', 'column': column.name,
                       'expected': column.nullable, 'actual': actual.get('nullable')}
        indexes = inspector.get_indexes(table.name, **table_ref)
        prefix_indexes = {item['name'] for item in indexes if (item.get('dialect_options') or {}).get('mysql_length')}
        unique = {tuple(item['column_names']) for item in inspector.get_unique_constraints(table.name, **table_ref)
                  if item.get('duplicates_index') not in prefix_indexes}
        unique.update(tuple(item['column_names']) for item in indexes
                      if item['unique'] and not (item.get('dialect_options') or {}).get('mysql_length'))
        pk = inspector.get_pk_constraint(table.name, **table_ref).get('constrained_columns') or []
        if tuple(pk) != tuple(table.primary_key.columns.keys()):
            yield {'table': table.fullname, 'kind': 'primary_key', 'expected': list(table.primary_key.columns.keys()), 'actual': pk}
        for constraint in table.constraints:
            if isinstance(constraint, UniqueConstraint) and tuple(constraint.columns.keys()) not in unique:
                yield {'table': table.fullname, 'kind': 'missing_unique', 'columns': list(constraint.columns.keys())}
        for index in sorted(table.indexes, key=lambda item: item.name):
            if not any(_index_matches(index, item) for item in indexes):
                yield {'table': table.fullname, 'kind': 'missing_index', 'index': index.name,
                       'columns': list(index.columns.keys()), 'unique': index.unique}


def main():
    from models.storage.database import Base, _register_system_entities, get_database
    from models.storage.schema_comments import apply_system_comments

    _register_system_entities()
    apply_system_comments(Base.metadata)
    engine = get_database().engine
    try:
        with engine.connect() as connection:
            differences = list(schema_differences(connection, Base.metadata))
    finally:
        engine.dispose()
    print(json.dumps(differences, ensure_ascii=False, indent=2))
    return int(bool(differences))


if __name__ == '__main__':
    raise SystemExit(main())

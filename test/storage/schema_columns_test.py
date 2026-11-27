from sqlalchemy import Column, DateTime, Integer, LargeBinary, MetaData, String, Table, Text, create_engine, inspect, text

from models.storage.schema_columns import ensure_missing_columns


def test_add_columns_preserves_data_extra_fields_and_existing_types():
    engine = create_engine('sqlite://')
    metadata = MetaData()
    Table('example', metadata, Column('id', Integer, primary_key=True),
          Column('name', String(20)), Column('editor', String(64)),
          Column('count', Integer, nullable=False, default=0))
    with engine.begin() as connection:
        connection.execute(text('CREATE TABLE example (id INTEGER PRIMARY KEY, name VARCHAR(100), extra TEXT)'))
        connection.execute(text("INSERT INTO example VALUES (1, 'old', 'retain')"))
    ensure_missing_columns(engine, metadata)
    ensure_missing_columns(engine, metadata)
    columns = {c['name']: c for c in inspect(engine).get_columns('example')}
    assert columns['name']['type'].length == 100
    assert 'extra' in columns
    with engine.connect() as connection:
        assert connection.execute(text('SELECT name, extra, editor, count FROM example')).one() == ('old', 'retain', None, 0)
    engine.dispose()


def test_unsafe_required_column_blocks_before_any_addition():
    engine = create_engine('sqlite://')
    metadata = MetaData()
    Table('example', metadata, Column('id', Integer), Column('safe', String(20)), Column('required', String(20), nullable=False))
    with engine.begin() as connection:
        connection.execute(text('CREATE TABLE example (id INTEGER)'))
        connection.execute(text('INSERT INTO example VALUES (1)'))
    try:
        ensure_missing_columns(engine, metadata)
    except RuntimeError as error:
        assert 'example.required' in str(error)
    else:
        raise AssertionError('missing required historical value must block startup')
    assert [c['name'] for c in inspect(engine).get_columns('example')] == ['id']
    engine.dispose()


def test_server_default_and_empty_table_required_column():
    engine = create_engine('sqlite://')
    metadata = MetaData()
    Table('populated', metadata, Column('id', Integer), Column('state', String(20), nullable=False, server_default='ready'))
    Table('empty', metadata, Column('id', Integer), Column('required', String(20), nullable=False))
    with engine.begin() as connection:
        connection.execute(text('CREATE TABLE populated (id INTEGER)'))
        connection.execute(text('INSERT INTO populated VALUES (1)'))
        connection.execute(text('CREATE TABLE empty (id INTEGER)'))
    ensure_missing_columns(engine, metadata)
    with engine.connect() as connection:
        assert connection.execute(text('SELECT state FROM populated')).scalar() == 'ready'
    assert not inspect(engine).get_columns('empty')[1]['nullable']
    engine.dispose()


def test_callable_defaults_do_not_invent_historical_values():
    engine = create_engine('sqlite://')
    metadata = MetaData()
    Table('example', metadata, Column('id', Integer), Column('required', String(20), nullable=False, default=lambda: 'generated'))
    with engine.begin() as connection:
        connection.execute(text('CREATE TABLE example (id INTEGER)'))
        connection.execute(text('INSERT INTO example VALUES (1)'))
    try:
        ensure_missing_columns(engine, metadata)
    except RuntimeError as error:
        assert 'example.required' in str(error)
    else:
        raise AssertionError('callable defaults are not historical backfill rules')
    engine.dispose()


def test_workflow_lease_columns_add_to_existing_run_history():
    engine = create_engine('sqlite://')
    metadata = MetaData()
    Table(
        'jxai_workflow_run', metadata,
        Column('run_id', String(32), primary_key=True),
        Column('worker_id', String(64), nullable=True),
        Column('heartbeat_at', DateTime, nullable=True),
    )
    with engine.begin() as connection:
        connection.execute(text(
            'CREATE TABLE jxai_workflow_run '
            '(run_id VARCHAR(32) PRIMARY KEY, status VARCHAR(20), input_json TEXT)'
        ))
        connection.execute(text(
            "INSERT INTO jxai_workflow_run VALUES ('old-run', 'running', '{}')"
        ))

    ensure_missing_columns(engine, metadata)
    columns = {column['name'] for column in inspect(engine).get_columns('jxai_workflow_run')}
    assert {'worker_id', 'heartbeat_at'} <= columns
    with engine.connect() as connection:
        row = connection.execute(text(
            'SELECT status, input_json, worker_id, heartbeat_at FROM jxai_workflow_run WHERE run_id = :run_id'
        ), {'run_id': 'old-run'}).one()
    assert row == ('running', '{}', None, None)
    engine.dispose()


def test_mysql_ddl_quotes_names_and_preserves_declared_type_default():
    from sqlalchemy.dialects import mysql
    from models.storage.schema_columns import AddColumn
    table = Table('order', MetaData(), Column('select', String(64), nullable=False, server_default='ready'))
    sql = str(AddColumn(table, table.c.select).compile(dialect=mysql.dialect()))
    assert 'ALTER TABLE `order` ADD COLUMN `select` VARCHAR(64)' in sql
    assert "NOT NULL DEFAULT 'ready'" in sql


def test_mysql_text_and_blob_backfill_resumes_after_interrupted_ddl():
    from contextlib import contextmanager
    from unittest.mock import patch
    from sqlalchemy.dialects import mysql
    from sqlalchemy.exc import OperationalError

    metadata = MetaData()
    Table('order', metadata, Column('id', Integer, primary_key=True),
          Column('select', Text, nullable=False, default='[]', comment='original comment'),
          Column('binary', LargeBinary, nullable=False, default=b'\x01'))

    class Engine:
        dialect = mysql.dialect()
        actual = [{'name': 'id'}]
        statements = []
        fail_once = True

        def has_table(self, name, **kwargs):
            return True

        def get_columns(self, name, **kwargs):
            return self.actual[:]

        @contextmanager
        def connect(self):
            yield self

        begin = connect

        def execute(self, statement):
            compiled = statement.compile(dialect=self.dialect)
            sql = str(compiled)
            self.statements.append((sql, compiled.params))
            if 'ADD COLUMN' in sql:
                assert 'DEFAULT' not in sql and 'NOT NULL' not in sql
                self.actual.append({'name': statement.column.name, 'nullable': True, 'comment': statement.column.comment})
            if sql.startswith('UPDATE') and self.fail_once:
                self.fail_once = False
                raise OperationalError(sql, compiled.params, RuntimeError('simulated interrupted migration'))
            if 'MODIFY COLUMN' in sql:
                assert 'DEFAULT' not in sql and 'NOT NULL' in sql
                target = next(c for c in self.actual if c['name'] == statement.column.name)
                target.update(nullable=False, comment=statement.column.comment)
            return self

        rowcount = 0

        def first(self):
            return (1,)

        def scalar(self):
            return None

    engine = Engine()
    with patch('models.storage.schema_columns.inspect', return_value=engine):
        try:
            ensure_missing_columns(engine, metadata)
        except RuntimeError as error:
            assert 'order.select' in str(error)
        else:
            raise AssertionError('expected injected interruption')
        ensure_missing_columns(engine, metadata)
        count = len(engine.statements)
        ensure_missing_columns(engine, metadata)
    assert len(engine.statements) == count
    assert sum('ADD COLUMN `select`' in sql for sql, _ in engine.statements) == 1
    backfills = [(sql, params) for sql, params in engine.statements if sql.startswith('UPDATE')]
    assert all('IS NULL' in sql and 'LIMIT 1000' in sql for sql, _ in backfills)
    assert any('[]' in params.values() for _, params in backfills)
    assert any(b'\x01' in params.values() for _, params in backfills)
    assert any("COMMENT 'original comment'" in sql for sql, _ in engine.statements if 'MODIFY COLUMN' in sql)


def test_schema_preflight_reports_drift_without_changing_old_schema():
    from sqlalchemy import UniqueConstraint
    from scripts.check_schema_drift import schema_differences

    engine = create_engine('sqlite://')
    metadata = MetaData()
    Table('example', metadata, Column('id', Integer, primary_key=True),
          Column('code', String(30), unique=True), Column('status', String(20), index=True),
          UniqueConstraint('status', 'code'))
    with engine.begin() as connection:
        connection.execute(text('CREATE TABLE example (id INTEGER NOT NULL PRIMARY KEY, code VARCHAR(40), extra TEXT)'))
    ensure_missing_columns(engine, metadata)
    with engine.connect() as connection:
        results = list(schema_differences(connection, metadata))
        assert sorted(item['kind'] for item in results) == ['column_type', 'missing_index', 'missing_unique', 'missing_unique']
        assert inspect(connection).get_indexes('example') == []
        assert 'extra' in {item['name'] for item in inspect(connection).get_columns('example')}
    engine.dispose()

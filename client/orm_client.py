"""Execute mapped business statements with the existing row/result contract.

Native database clients are reserved for user-defined and external-table SQL.
Sessions belong to an operation or an explicit transaction, never a worker.
"""
import logging
import threading
from contextlib import asynccontextmanager, contextmanager

from models.storage.database import Base, get_database, insert_missing, schema_initialization_lock

logger = logging.getLogger(__name__)


class ORMClient:
    def __init__(self, database=None):
        self.database = database
        self._local = threading.local()

    @property
    def last_error(self):
        return getattr(self._local, 'error', None)

    @property
    def storage(self):
        return self.database or get_database()

    @contextmanager
    def transaction(self):
        if getattr(self._local, 'session', None) is not None:
            yield self
            return
        with self.storage.transaction() as session:
            self._local.session = session
            try:
                yield self
            finally:
                self._local.session = None

    @contextmanager
    def _session(self):
        session = getattr(self._local, 'session', None)
        if session is not None:
            yield session
        else:
            with self.storage.transaction() as session:
                yield session

    def _execute(self, statement, params, operation):
        if isinstance(statement, str):
            raise TypeError('系统业务数据必须使用 ORM 表达式')
        self._local.error = None
        try:
            with self._session() as session:
                bindings = {f'p{index}': value for index, value in enumerate(params)} if isinstance(params, (tuple, list)) else (params or {})
                if statement.get_execution_options().get('insert_missing'):
                    if session.bind.dialect.name == 'mysql':
                        from sqlalchemy.dialects.mysql import insert
                        primary = next(iter(statement.table.primary_key.columns))
                        statement = insert(statement.table).values(statement._values).on_duplicate_key_update({primary.name: primary})
                    else:
                        from sqlalchemy.dialects.sqlite import insert
                        statement = insert(statement.table).values(statement._values).on_conflict_do_nothing()
                result = session.execute(statement, bindings)
                if operation == 'query':
                    return [dict(row) for row in result.mappings()]
                if operation == 'insert':
                    return result.inserted_primary_key[0]
                return result.rowcount
        except Exception as exc:
            self._local.error = exc
            if operation == 'query' or getattr(self._local, 'session', None) is not None:
                raise
            # Preserve the caller's existing error handling without logging values.
            logger.warning('ORM operation failed: %s', type(exc).__name__)
            return None if operation == 'query' else 0

    def execute_query(self, statement, params=None):
        return self._execute(statement, params, 'query')

    def execute_update(self, statement, params=None):
        return self._execute(statement, params, 'update')

    def execute_insert(self, statement, params=None):
        return self._execute(statement, params, 'insert')

    def ensure_table_exists(self, *models):
        self._local.error = None
        try:
            engine = self.storage.engine
            with schema_initialization_lock(engine):
                Base.metadata.create_all(engine, tables=[model.__table__ for model in models])
            return True
        except Exception as exc:
            self._local.error = exc
            return False

    def insert_missing(self, model, values):
        self._local.error = None
        try:
            with self._session() as session:
                insert_missing(session, model, values)
            return 1
        except Exception as exc:
            self._local.error = exc
            if getattr(self._local, 'session', None) is not None:
                raise
            return 0

    def execute_many(self, statement, rows):
        with self.transaction():
            return sum(self.execute_update(statement, row) for row in rows)


def missing_insert(table):
    """Insert an idempotent record without overwriting an existing unique key."""
    from sqlalchemy import insert
    return insert(table).execution_options(insert_missing=True)


class AsyncORMClient:
    """Explicit Session participation; errors are raised to the owning operation."""
    def __init__(self, database):
        self.database = database

    @asynccontextmanager
    async def transaction(self, *, session=None):
        if session is not None:
            self.database.check_session(session)
            yield session
        else:
            async with self.database.transaction() as owned:
                yield owned

    async def _execute(self, statement, params, operation, session):
        if isinstance(statement, str):
            raise TypeError('系统业务数据必须使用 ORM 表达式')
        async with self.transaction(session=session) as active:
            bindings = {f'p{index}': value for index, value in enumerate(params)} if isinstance(params, (tuple, list)) else (params or {})
            if statement.get_execution_options().get('insert_missing'):
                if active.bind.dialect.name == 'mysql':
                    from sqlalchemy.dialects.mysql import insert
                    primary = next(iter(statement.table.primary_key.columns))
                    statement = insert(statement.table).values(statement._values).on_duplicate_key_update({primary.name: primary})
                else:
                    from sqlalchemy.dialects.sqlite import insert
                    statement = insert(statement.table).values(statement._values).on_conflict_do_nothing()
            result = await active.execute(statement, bindings)
            if operation == 'query':
                return [dict(row) for row in result.mappings()]
            if operation == 'insert':
                return result.inserted_primary_key[0]
            return result.rowcount

    async def execute_query(self, statement, params=None, *, session=None):
        return await self._execute(statement, params, 'query', session)

    async def execute_insert(self, statement, params=None, *, session=None):
        return await self._execute(statement, params, 'insert', session)

    async def execute_update(self, statement, params=None, *, session=None):
        return await self._execute(statement, params, 'update', session)

    async def execute_many(self, statement, rows, *, session=None):
        async with self.transaction(session=session) as active:
            affected = 0
            for row in rows:
                affected += await self.execute_update(statement, row, session=active)
            return affected

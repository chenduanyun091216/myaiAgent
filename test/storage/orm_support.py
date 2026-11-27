"""Disposable ORM database for service and API regressions."""
from sqlalchemy import create_engine, select
from sqlalchemy.pool import StaticPool
from sqlalchemy.sql.dml import Insert
from client.orm_client import ORMClient
from models.storage.database import BusinessDatabase
from models.files.entities import StoredFile, FileGroupMember
from test.storage.statements import record_statement


class MemoryDatabase(ORMClient):
    def __init__(self):
        engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread': False})
        database = BusinessDatabase(engine)
        database.init_tables()
        super().__init__(database)
        self.queries = []
        self.fail_insert = False

    @ORMClient.last_error.setter
    def last_error(self, value):
        self._local.error = value

    @property
    def rows(self):
        return self.execute_query(select(*StoredFile.__table__.c))

    @property
    def members(self):
        return self.execute_query(select(*FileGroupMember.__table__.c))

    def execute_query(self, statement, params=None):
        self.queries.append(record_statement(statement, params))
        return super().execute_query(statement, params)

    def execute_update(self, statement, params=None):
        if self.fail_insert and isinstance(statement, Insert):
            self._local.error = RuntimeError('unavailable')
            return 0
        return super().execute_update(statement, params)

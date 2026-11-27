from test.storage.statements import record_statement
import unittest

from models.vector.service import VectorService


class MemoryDatabase:
    last_error = None

    def __init__(self):
        self.sql = None
        self.params = None

    def ensure_table_exists(self, _schema):
        return True

    def execute_update(self, sql, params=()):
        sql, params = record_statement(sql, params)
        self.sql = sql
        self.params = params
        return 2


class VectorServiceDeleteTest(unittest.TestCase):
    def test_delete_documents_scopes_by_collection_and_ids(self):
        from test.storage.orm_support import MemoryDatabase as ORMDatabase
        from models.vector.entities import VectorDocument
        from sqlalchemy import insert, select
        database = ORMDatabase()
        self.addCleanup(database.storage.engine.dispose)
        # The staging schema uses a global ID primary key; assert valid fixture inserts.
        for collection, identity in [('knowledge', 'doc-a'), ('knowledge', 'doc-b'), ('other', 'doc-c')]:
            self.assertEqual(database.execute_update(insert(VectorDocument.__table__).values(id=identity, collection_name=collection, document='body')), 1)
        deleted = VectorService(orm_client=database).delete_documents('knowledge', ['doc-a', 'doc-b', 'doc-c'])
        self.assertEqual(deleted, 2)
        remaining = database.execute_query(select(VectorDocument.id, VectorDocument.collection_name))
        self.assertEqual(remaining, [{'id': 'doc-c', 'collection_name': 'other'}])


if __name__ == "__main__":
    unittest.main()

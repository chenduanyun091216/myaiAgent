"""Reject invalid legacy vector IDs before attempting primary-key DDL."""

import unittest

from sqlalchemy import Column, MetaData, String, Table, create_engine, insert

from models.storage.schema import ensure_vector_document_primary_key


class VectorPrimaryKeyTest(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://')
        self.addCleanup(self.engine.dispose)
        metadata = MetaData()
        self.table = Table('jxai_vector_documents', metadata, Column('id', String(90)))
        metadata.create_all(self.engine)

    def test_null_id_is_rejected_before_ddl(self):
        with self.engine.begin() as connection:
            connection.execute(insert(self.table), [{'id': None}])
        with self.assertRaisesRegex(RuntimeError, '存在空值或重复值'):
            ensure_vector_document_primary_key(self.engine)

    def test_duplicate_id_is_rejected_before_ddl(self):
        with self.engine.begin() as connection:
            connection.execute(insert(self.table), [{'id': 'same'}, {'id': 'same'}])
        with self.assertRaisesRegex(RuntimeError, '存在空值或重复值'):
            ensure_vector_document_primary_key(self.engine)


if __name__ == '__main__':
    unittest.main()

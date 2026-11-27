"""Reproduce an existing configuration table missing its cache revision column."""
from unittest.mock import patch

from sqlalchemy import Column, MetaData, String, Table, Text, create_engine, inspect, select
from models.storage.database import BusinessDatabase
from models.manager.settings import RuntimeSetting, load_setting, save_setting
from test.storage.support import MemoryRedis


def test_existing_configuration_table_gets_revision_without_changing_saved_values():
    engine = create_engine('sqlite://')
    metadata = MetaData()
    old = Table('jxai_runtime_config', metadata,
                Column('key', String(191), primary_key=True), Column('value_json', Text, nullable=False))
    metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(old.insert().values(key='test-config', value_json='{"rag_top_k":22}'))
    database = BusinessDatabase(engine)
    try:
        database.init_tables()
        database.init_tables()  # Repeated startup must be idempotent.
        with patch('models.storage.database._database', database), \
                patch('models.manager.settings.get_redis', return_value=MemoryRedis()):
            assert load_setting('test-config') == {'rag_top_k': 22}
            assert save_setting('test-config', {'new_value': True}) == {'rag_top_k': 22, 'new_value': True}
        with database.transaction() as session:
            assert session.scalar(select(RuntimeSetting.revision)) == 1
        assert 'revision' in {column['name'] for column in inspect(engine).get_columns(old.name)}
    finally:
        engine.dispose()

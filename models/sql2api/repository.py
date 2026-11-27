"""Durable catalog in the existing runtime-settings table, serialized across workers."""
import json
from sqlalchemy import select
from models.manager.settings import RuntimeSetting
from models.storage.database import get_database, get_async_database, insert_missing

KEY = 'myai:sql2api:catalog'


class Conflict(ValueError):
    pass


class Repository:
    def __init__(self, database=None):
        self.database = database or get_database()

    def read(self):
        with self.database.transaction() as session:
            row = session.get(RuntimeSetting, KEY)
            return (json.loads(row.value_json), row.revision) if row else ({'folders': []}, 0)

    def change(self, revision, update):
        with self.database.transaction() as session:
            insert_missing(session, RuntimeSetting, {'key': KEY, 'value_json': '{"folders":[]}', 'revision': 0})
            row = session.scalar(select(RuntimeSetting).where(RuntimeSetting.key == KEY).with_for_update())
            if type(revision) is not int or revision != row.revision:
                raise Conflict('数据已被其他操作更新，请刷新目录后重试（当前编辑内容尚未保存）')
            catalog = json.loads(row.value_json)
            update(catalog)
            encoded = json.dumps(catalog, ensure_ascii=False, allow_nan=False)
            if len(encoded.encode('utf-8')) > 4 * 1024 * 1024:
                raise ValueError('接口目录总配置超过 4MB')
            row.value_json = encoded
            row.revision += 1
            return catalog, row.revision


class AsyncRepository:
    def __init__(self, database=None):
        self.database = database or get_async_database()

    async def read(self):
        async with self.database.transaction() as session:
            row = await session.get(RuntimeSetting, KEY)
            return (json.loads(row.value_json), row.revision) if row else ({'folders': []}, 0)

    async def change(self, revision, update):
        async with self.database.transaction() as session:
            await session.run_sync(insert_missing, RuntimeSetting, {'key': KEY, 'value_json': '{"folders":[]}', 'revision': 0})
            row = await session.scalar(select(RuntimeSetting).where(RuntimeSetting.key == KEY).with_for_update())
            if type(revision) is not int or revision != row.revision:
                raise Conflict('数据已被其他操作更新，请刷新目录后重试（当前编辑内容尚未保存）')
            catalog = json.loads(row.value_json)
            update(catalog)
            encoded = json.dumps(catalog, ensure_ascii=False, allow_nan=False)
            if len(encoded.encode('utf-8')) > 4 * 1024 * 1024:
                raise ValueError('接口目录总配置超过 4MB')
            row.value_json = encoded
            row.revision += 1
            return catalog, row.revision

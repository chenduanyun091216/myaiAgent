"""Bounded read-only execution using the existing database connection pools."""
import base64
import json
import math
import asyncio
from datetime import date, datetime, time, timedelta
from decimal import Decimal


def json_value(value):
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return str(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return base64.b64encode(value).decode('ascii')
    return value


async def aquery(database, sql, params, *, client=None):
    if database != 'mysql':
        raise ValueError('SQL2API 仅支持 MySQL')
    import aiomysql

    if client is None:
        raise ValueError("SQL2API 执行需要已授权的业务数据源")
    async with client.connection() as connection:
        async with asyncio.timeout(15):
            await connection.rollback()
            async with connection.cursor(aiomysql.SSCursor) as cursor:
                await cursor.execute('START TRANSACTION READ ONLY')
                await cursor.execute(f'SELECT * FROM ({sql}) AS jxai_sql2api_result LIMIT 1001', params)
                names = [column[0] for column in cursor.description or ()]
                if not names or len(names) != len(set(names)):
                    raise ValueError('输出字段不能为空或重名，请使用 AS 指定唯一字段名')
                fetched = await cursor.fetchmany(1001)
                rows = [{name: json_value(row[index]) for index, name in enumerate(names)} for row in fetched[:1000]]
                mysql_types = {1: 'TINYINT', 2: 'SMALLINT', 3: 'INT', 4: 'FLOAT', 5: 'DOUBLE', 7: 'TIMESTAMP', 8: 'BIGINT', 10: 'DATE', 11: 'TIME', 12: 'DATETIME', 246: 'DECIMAL', 252: 'TEXT/BLOB', 253: 'VARCHAR', 254: 'CHAR'}
                columns = [{'name': item[0], 'type': mysql_types.get(item[1], str(item[1])), 'description': ''} for item in cursor.description]
                result = {'columns': columns, 'rows': rows, 'row_count': len(rows), 'has_more': len(fetched) > 1000, 'max_rows': 1000}
                if len(json.dumps(result, ensure_ascii=False).encode('utf-8')) > 4 * 1024 * 1024:
                    raise ValueError('查询结果超过 4MB，请缩小查询范围')
            await connection.rollback()
            return result

"""Metadata helpers scoped to the selected connection and its authorized tables."""

async def completion(client, source, prefix='', table=None, tables_only=False):
    prefix = str(prefix or '')[:64].casefold()
    allowed = source.settings['tables']
    tables = [{'name': name, 'type': '表'} for name in allowed if name.casefold().startswith(prefix)][:12]
    columns = []
    if table in allowed and not tables_only:
        rows = await client.execute_query(
            'SELECT COLUMN_NAME AS name, COLUMN_TYPE AS type, COLUMN_COMMENT AS description '
            'FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s '
            'ORDER BY ORDINAL_POSITION', (source.settings['schema'], table),
        )
        columns = [row for row in rows if row['name'].casefold().startswith(prefix)][:12]
    return {'tables': tables, 'columns': columns}

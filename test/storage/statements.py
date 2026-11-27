"""Compile ORM statements for existing protocol-level recording doubles.

These doubles check service decisions; persistence is covered by real isolated
SQLite/MySQL tests. Never use this renderer in application code.
"""
import re
from sqlalchemy.dialects.mysql import dialect
from sqlalchemy.dialects.mysql.base import MySQLCompiler
from sqlalchemy.sql.dml import Insert


class RecordedSQL(str):
    @staticmethod
    def _normalized(value):
        value = re.sub(r'\s+', '', value).lower().replace('`', '').replace('<>', '!=')
        value = re.sub(r'asanon_\d+', '', value)
        value = value.replace('not(exists(', 'notexists(').replace('or(exists(', 'orexists(')
        value = re.sub(r'when\(([^()]+)\)then', r'when\1then', value)
        return value

    def __contains__(self, value):
        return self._normalized(value) in self._normalized(str(self))

    def __eq__(self, other):
        return isinstance(other, str) and self._normalized(str(self)) == self._normalized(other)

    def startswith(self, value, *args):
        return self._normalized(str(self)).startswith(self._normalized(value))


class RecordingCompiler(MySQLCompiler):
    def visit_bindparam(self, bindparam, **kwargs):
        if re.fullmatch(r'p\d+', bindparam.key):
            return '%s'
        return self.render_literal_bindparam(bindparam, **kwargs)


def record_statement(statement, params=None):
    if isinstance(statement, str):
        return statement, params
    compiler_dialect = dialect()
    compiler_dialect.statement_compiler = RecordingCompiler
    sql = str(statement.compile(dialect=compiler_dialect))
    if getattr(statement, 'is_select', False):
        columns = list(statement.selected_columns)
        table = getattr(columns[0], 'table', None) if columns else None
        if table is not None and [column.name for column in columns] == list(table.c.keys()):
            sql = re.sub(r'^SELECT .*?\nFROM ', 'SELECT * FROM ', sql, count=1, flags=re.S)
    sql = re.sub(r' AS (\w+)', r' AS \1', sql)
    for table in set(re.findall(r'\b(jxai_\w+)\.', sql)):
        sql = sql.replace(table + '.', '')
    sql = sql.replace('CURRENT_TIMESTAMP()', 'CURRENT_TIMESTAMP').replace('CURRENT_DATE()', 'CURRENT_DATE')
    if isinstance(statement, Insert) and statement.get_execution_options().get('insert_missing'):
        sql = sql.replace('INSERT INTO', 'INSERT IGNORE INTO', 1)
    return RecordedSQL(sql), params or ()

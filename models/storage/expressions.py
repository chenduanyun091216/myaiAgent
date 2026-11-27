"""Portable database-clock expressions used by retention and task leases."""
from sqlalchemy import DateTime, Integer, literal
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.functions import FunctionElement


class date_offset(FunctionElement):
    type = DateTime()
    inherit_cache = True

    def __init__(self, timestamp, amount, unit='DAY'):
        if unit not in {'DAY', 'HOUR', 'SECOND'}:
            raise ValueError('Unsupported date unit')
        super().__init__(timestamp, amount, literal(unit))


@compiles(date_offset, 'mysql')
def _mysql_date_offset(element, compiler, **kwargs):
    timestamp, amount, unit = element.clauses
    return 'TIMESTAMPADD(%s, %s, %s)' % (unit.value, compiler.process(amount, **kwargs), compiler.process(timestamp, **kwargs))


@compiles(date_offset, 'sqlite')
def _sqlite_date_offset(element, compiler, **kwargs):
    timestamp, amount, unit = element.clauses
    return "datetime(%s, printf('%%d %s', %s))" % (compiler.process(timestamp, **kwargs), unit.value.lower(), compiler.process(amount, **kwargs))

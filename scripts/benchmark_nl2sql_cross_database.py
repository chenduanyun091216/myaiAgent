"""Score completed synthetic benchmark exports against independent MySQL reference queries.

JSONL input records contain round, domain, engine, mode, seconds, count, ids. A failed
request keeps its duration and uses null for count and ids. The supplied reader
must have access to the isolated blind_* schemas. This script only reads them.
"""
import argparse
import json
import os
from pathlib import Path

import pymysql


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('records', type=Path, nargs='?')
    parser.add_argument('--emit-fixtures', action='store_true', help='print SQL for a new isolated MySQL 5.7 instance')
    parser.add_argument('--port', type=int)
    args = parser.parse_args()
    fixtures = Path(__file__).resolve().parents[1] / 'test' / 'fixtures'
    if not args.emit_fixtures and (args.records is None or args.port is None):
        parser.error('scoring requires records and --port')
    gold = {}
    for fixture in sorted(fixtures.glob('nl2sql_cross_database_*.json')):
        for case in json.loads(fixture.read_text(encoding="utf-8")):
            domain, oracle = case['domain'], case['oracle']
            if args.emit_fixtures:
                print(f'CREATE DATABASE blind_{domain} CHARACTER SET utf8mb4;')
                print(f'USE blind_{domain};')
                print(case['ddl'] + ';')
                rows = case['rows'].copy()
                if 'fill' in case:
                    start, size, prefix, *extra = case['fill']
                    rows.extend([start + i, prefix + str(i), *extra] for i in range(size))
                for row in rows:
                    values = ', '.join(pymysql.converters.escape_item(v, 'utf8mb4') for v in row)
                    print(f"INSERT INTO {case['table']} VALUES ({values});")
                continue
            with pymysql.connect(host='127.0.0.1', port=args.port, database='blind_' + domain,
                                 user='blindreader', password=os.environ['NL2SQL_BLIND_READER_PASSWORD']) as db:
                with db.cursor() as cursor:
                    cursor.execute(oracle)
                    ids = sorted(row[0] for row in cursor.fetchall())
                    cursor.execute('SELECT COUNT(*) FROM (' + oracle + ') AS reference_rows')
                    gold[domain] = cursor.fetchone()[0], ids
    if args.emit_fixtures:
        return
    seen = set()
    for line in args.records.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        key = tuple(record[k] for k in ('round', 'engine', 'domain', 'mode'))
        if key in seen:
            raise ValueError(f'Duplicate measurement {key}')
        seen.add(key)
        count, ids = gold[record['domain']]
        actual = record['ids']
        record['count_correct'] = type(record['count']) is int and record['count'] == count
        record['detail_correct'] = isinstance(actual, list) and sorted(actual) == ids
        record['complete'] = record['count_correct'] and record['detail_correct']
        print(json.dumps(record, ensure_ascii=False))


if __name__ == '__main__':
    main()

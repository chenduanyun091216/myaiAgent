"""Opt-in real configured LLM acceptance using only an in-memory synthetic database."""
import json
import os
import sqlite3
import time
import unittest
from types import SimpleNamespace

from sqlglot import parse_one

from client.llm_client import get_llm_client
from config import ENV
from models.database_workbench.ai_sql import AiSqlService
from models.database_workbench.ai_sql_draft_cache import AiSqlDraftCache
from test.database_workbench.ai_sql_index_test import FakeRedis
from test.database_workbench.ai_sql_test import FakeIndex


@unittest.skipUnless(os.getenv('JXAI_TEST_WORKBENCH_LLM') == '1', 'real model acceptance is opt-in')
class AiSqlRealModelTest(unittest.TestCase):
    def test_uncertain_gender_mapping_returns_four_column_annotated_draft(self):
        objects = [{'name': 'demo_staff', 'type': 'TABLE', 'comment': '员工表', 'columns': [
            {'name': 'city_name', 'type': 'VARCHAR(40)', 'nullable': True, 'comment': '地市名称'},
            {'name': 'gender', 'type': 'VARCHAR(8)', 'nullable': True, 'comment': '性别'},
        ], 'unique_keys': [], 'foreign_keys': []}]
        client = get_llm_client()
        client.timeout = 15
        service = AiSqlService(index=FakeIndex(objects), llm_client_provider=lambda: client, value_sampler=SimpleNamespace(sample=lambda *_args: {}))
        result = service.generate('mysql', '各地市员工数量统计，四列：地市、员工数，男性员工数，女性员工数')
        self.assertTrue(result['can_insert'])
        self.assertIsNone(result['clarification'])
        self.assertTrue(result['warnings'])
        self.assertIn('-- 注意：', result['sql'])
        self.assertEqual(len(parse_one(result['sql'], read='mysql').expressions), 4)

    def test_employee_questions_against_synthetic_results(self):
        objects = [{'name': 'demo_staff', 'type': 'TABLE', 'comment': '员工表', 'columns': [
            {'name': 'city_name', 'type': 'VARCHAR(40)', 'nullable': True, 'comment': '地市名称'},
            {'name': 'gender', 'type': 'VARCHAR(8)', 'nullable': True, 'comment': '性别：男、女'},
        ], 'unique_keys': [], 'foreign_keys': []}]
        client = get_llm_client()
        client.timeout = 15
        redis = FakeRedis()
        service = AiSqlService(index=FakeIndex(objects), llm_client_provider=lambda: client, draft_cache=AiSqlDraftCache(lambda: redis))
        connection = sqlite3.connect(':memory:')
        self.addCleanup(connection.close)
        connection.execute('CREATE TABLE demo_staff(city_name TEXT, gender TEXT)')
        connection.executemany('INSERT INTO demo_staff VALUES (?, ?)', [
            ('演示甲市', '男'), ('演示甲市', '女'), ('演示乙市', '女'),
        ])
        cases = [
            ('各地市员工数量统计', [('演示甲市', 2), ('演示乙市', 1)]),
            ('各地市员工数量统计，四列：地市、员工数，男性员工数，女性员工数', [('演示甲市', 2, 1, 1), ('演示乙市', 1, 0, 1)]),
            ('统计男性员工人数', [(1,)]),
            ('统计女性员工人数', [(2,)]),
        ]
        timings = []
        first_warnings = []
        for question, expected in cases:
            with self.subTest(question=question):
                started = time.perf_counter()
                result = service.generate('mysql', question)
                self.assertTrue(result['can_insert'])
                self.assertEqual(result['generation_path'], 'vanna_mschema')
                sql = parse_one(result['sql'], read='mysql').sql(dialect='sqlite', comments=False)
                self.assertEqual(sorted(connection.execute(sql).fetchall()), sorted(expected))
                if question == cases[0][0]:
                    first_warnings = result['warnings']
                timings.append(round((time.perf_counter() - started) * 1000, 2))
        started = time.perf_counter()
        cached = service.generate('mysql', cases[0][0])
        self.assertEqual(cached['generation_path'], 'vanna_mschema' if first_warnings else 'validated_draft_cache')
        self.assertTrue(cached['can_insert'])
        cache_ms = round((time.perf_counter() - started) * 1000, 2)
        print(json.dumps({'environment': ENV, 'client': type(client).__name__, 'case_ms': timings, 'cached_case_ms': cache_ms, 'fixture': 'synthetic SQLite; fake Redis for draft cache'}, ensure_ascii=False))

"""Isolated regressions for schema checks on concurrent workspace requests."""
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from agent.agent_studio.service import AgentStudioService
from client.orm_client import ORMClient
from models.storage.database import BusinessDatabase, schema_initialization_lock


class SchemaInitializationTest(unittest.TestCase):
    def test_new_service_instances_reuse_successful_schema_check(self):
        engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread': False})
        client = ORMClient(BusinessDatabase(engine))
        try:
            with patch.object(client, 'ensure_table_exists', wraps=client.ensure_table_exists) as ensure:
                AgentStudioService(mysql_client=client).init_tables()
                with ThreadPoolExecutor(max_workers=6) as workers:
                    list(workers.map(lambda _: AgentStudioService(mysql_client=client).init_tables(), range(12)))
                self.assertEqual(ensure.call_count, 1, 'workspace requests must not repeat DDL and reflection')
        finally:
            engine.dispose()

    def test_failed_initialization_is_retried_and_other_engine_is_not_skipped(self):
        for _ in range(2):
            engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread': False})
            client = ORMClient(BusinessDatabase(engine))
            ensure = client.ensure_table_exists
            try:
                with patch.object(client, 'ensure_table_exists', side_effect=[False, True]) as mocked:
                    with self.assertRaises(RuntimeError):
                        AgentStudioService(mysql_client=client).init_tables()
                    # Create only this isolated schema before the retry's reflection.
                    from models.agent_studio.entities import StudioAgent, StudioRun, StudioConversation, StudioMessage, StudioWorkspaceFile
                    ensure(StudioAgent, StudioRun, StudioConversation, StudioMessage, StudioWorkspaceFile)
                    AgentStudioService(mysql_client=client).init_tables()
                    self.assertEqual(mocked.call_count, 2)
            finally:
                engine.dispose()

    def test_waiting_schema_thread_does_not_occupy_the_second_connection(self):
        slots = threading.BoundedSemaphore(2)
        database_lock = threading.Lock()
        second_connected = threading.Event()
        holder_entered = threading.Event()

        class Engine:
            dialect = SimpleNamespace(name='mysql')
            url = SimpleNamespace(database='isolated-schema-test')

            @contextmanager
            def connect(self):
                if not slots.acquire(timeout=0.2):
                    raise TimeoutError('two-connection pool exhausted')
                if holder_entered.is_set():
                    second_connected.set()
                try:
                    yield self
                finally:
                    slots.release()

            def scalar(self, statement):
                if 'get_lock' in str(statement):
                    return int(database_lock.acquire(timeout=1))
                database_lock.release()
                return 1

        engine = Engine()

        def holder():
            with schema_initialization_lock(engine):
                holder_entered.set()
                # An unfixed waiter checks out the last slot before waiting in GET_LOCK.
                second_connected.wait(0.1)
                with engine.connect():
                    pass

        def waiter():
            self.assertTrue(holder_entered.wait(1))
            with schema_initialization_lock(engine):
                with engine.connect():
                    pass

        with ThreadPoolExecutor(max_workers=2) as workers:
            first = workers.submit(holder)
            second = workers.submit(waiter)
            first.result(timeout=3)
            second.result(timeout=3)
        self.assertTrue(slots.acquire(blocking=False))
        self.assertTrue(slots.acquire(blocking=False), 'all connections must be returned')


if __name__ == '__main__':
    unittest.main()

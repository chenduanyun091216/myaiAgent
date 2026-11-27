"""Opt-in worker-recovery regression against a disposable socket-only MySQL instance."""
import multiprocessing
import os
import unittest
import uuid
from datetime import datetime, timedelta

from sqlalchemy import create_engine, insert, select
from sqlalchemy.engine import URL
from sqlalchemy.schema import CreateSchema, DropSchema

from client.orm_client import ORMClient
from models.storage.database import Base, BusinessDatabase
from models.workflow.entities import WorkflowRun
from models.workflow.service import WorkflowService


def _claim_workflow_run(socket, schema, run_id, worker_id, barrier, results):
    engine = _workflow_engine(socket, schema)
    try:
        service = WorkflowService(ORMClient(BusinessDatabase(engine)))
        barrier.wait(timeout=10)
        results.put((os.getpid(), service._claim_run(run_id, worker_id=worker_id)))
    finally:
        engine.dispose()


def _leave_running_run_and_crash(socket, schema, run_id):
    engine = _workflow_engine(socket, schema)
    service = WorkflowService(ORMClient(BusinessDatabase(engine)))
    service.mysql_client.execute_update(insert(WorkflowRun.__table__).values(
        run_id=run_id,
        workflow_id=7,
        status="running",
        input_json="{}",
        created_by="tester",
        worker_id="crashed-worker",
        heartbeat_at=datetime.now(),
    ))
    os._exit(23)


def _workflow_engine(socket, schema):
    return create_engine(
        URL.create(
            "mysql+pymysql",
            username="root",
            database=schema,
            query={"unix_socket": socket},
        ),
        pool_size=1,
        max_overflow=0,
    )


@unittest.skipUnless(os.environ.get("WORKFLOW_TEST_MYSQL_SOCKET"), "requires disposable socket-only MySQL")
class WorkflowRecoveryMySQLTest(unittest.TestCase):
    def test_multiworker_claim_crash_recovery_and_late_worker_fencing(self):
        socket = os.environ["WORKFLOW_TEST_MYSQL_SOCKET"]
        self.assertTrue(socket.startswith("/private/tmp/workflow-mysql-qa."), "never use a business database socket")
        admin = create_engine(
            URL.create("mysql+pymysql", username="root", query={"unix_socket": socket})
        )
        schema = "workflow_recovery_qa_" + uuid.uuid4().hex[:12]
        with admin.begin() as connection:
            connection.execute(CreateSchema(schema, if_not_exists=True))
        engine = _workflow_engine(socket, schema)
        database = BusinessDatabase(engine)
        Base.metadata.create_all(engine, tables=[WorkflowRun.__table__])
        orm = ORMClient(database)
        run_id = "queued-" + uuid.uuid4().hex[:20]
        crash_run_id = "crash-" + uuid.uuid4().hex[:20]
        context = multiprocessing.get_context("spawn")
        try:
            orm.execute_update(insert(WorkflowRun.__table__).values(
                run_id=run_id,
                workflow_id=7,
                status="queued",
                input_json="{}",
                created_by="tester",
                worker_id="worker-a",
                heartbeat_at=datetime.now(),
            ))
            barrier = context.Barrier(2)
            results = context.Queue()
            workers = [context.Process(
                target=_claim_workflow_run,
                args=(socket, schema, run_id, worker_id, barrier, results),
            ) for worker_id in ("worker-a", "worker-b")]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join(15)
                self.assertFalse(worker.is_alive(), "claim worker did not finish")
                self.assertEqual(worker.exitcode, 0)
            claim_results = [results.get(timeout=2) for _ in workers]
            results.close()
            self.assertEqual(len({pid for pid, _claimed in claim_results}), 2)
            self.assertEqual(sorted(claimed for _pid, claimed in claim_results), [False, True])
            service = WorkflowService(orm)
            self.assertEqual(service._update_run(run_id, "succeeded", worker_id="worker-a"), 1)

            crashed_worker = context.Process(
                target=_leave_running_run_and_crash,
                args=(socket, schema, crash_run_id),
            )
            crashed_worker.start()
            crashed_worker.join(15)
            self.assertFalse(crashed_worker.is_alive(), "crash fixture did not exit")
            self.assertEqual(crashed_worker.exitcode, 23)

            recovery_time = datetime.now() + timedelta(seconds=5)
            self.assertEqual(service._recover_stale_runs(now=recovery_time, lease_seconds=1), 1)
            self.assertEqual(service._update_run(
                crash_run_id,
                "succeeded",
                worker_id="crashed-worker",
                output_json={"late": True},
            ), 0)
            row = orm.execute_query(
                select(WorkflowRun.__table__).where(WorkflowRun.run_id == crash_run_id)
            )[0]
            self.assertEqual(row["status"], "failed")
            self.assertIn("手动重新运行", row["error_text"])
        finally:
            engine.dispose()
            with admin.begin() as connection:
                connection.execute(DropSchema(schema, if_exists=True))
            admin.dispose()


if __name__ == "__main__":
    unittest.main()

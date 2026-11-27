import os
import tempfile
import unittest
from unittest.mock import patch

from client.orm_client import ORMClient
from config import config
from models.workflow.contracts import WorkflowCapacityError
from models.workflow.service import WorkflowService
from test.storage.support import isolated_storage
from test.workflow import workflow_service_test


class WorkflowMultiworkerTest(unittest.TestCase):
    def test_pending_limit_is_shared_by_web_service_instances(self):
        workflow = {"id": 7, "definition": workflow_service_test.WorkflowServiceTest().valid_definition()}
        with isolated_storage() as (database, _redis), tempfile.TemporaryDirectory() as directory, \
                patch.dict(os.environ, {"JXAI_PROCESS_ROLE": "web"}), \
                patch.object(config, 'WORKFLOW_RUN_DIR', directory), \
                patch.object(config, 'WORKFLOW_MAX_PENDING_RUNS', 1):
            first = WorkflowService(ORMClient(database))
            first.create_run(workflow, {'value': 2}, 'tester')
            second = WorkflowService(ORMClient(database))
            with self.assertRaises(WorkflowCapacityError):
                second.create_run(workflow, {'value': 3}, 'tester')

    def test_queued_upload_bytes_limit_is_shared(self):
        workflow = {"id": 7, "definition": workflow_service_test.WorkflowServiceTest().valid_definition()}
        with isolated_storage() as (database, _redis), tempfile.TemporaryDirectory() as directory, \
                patch.dict(os.environ, {"JXAI_PROCESS_ROLE": "web"}), \
                patch.object(config, 'WORKFLOW_RUN_DIR', directory), \
                patch.object(config, 'WORKFLOW_MAX_PENDING_RUNS', 0), \
                patch.object(config, 'WORKFLOW_MAX_QUEUED_FILE_BYTES', 4):
            WorkflowService(ORMClient(database)).create_run(
                workflow, {'value': 2}, 'tester', [('a.txt', b'abc', 'text/plain')])
            with self.assertRaises(WorkflowCapacityError):
                WorkflowService(ORMClient(database)).create_run(
                    workflow, {'value': 3}, 'tester', [('b.txt', b'def', 'text/plain')])

    def test_async_run_is_claimed_elsewhere_with_its_original_input(self):
        workflow = {"id": 7, "definition": workflow_service_test.WorkflowServiceTest().valid_definition()}
        with isolated_storage() as (database, _redis), tempfile.TemporaryDirectory() as directory, \
                patch.dict(os.environ, {"JXAI_PROCESS_ROLE": "web"}), \
                patch.object(config, 'WORKFLOW_RUN_DIR', directory):
            web = WorkflowService(ORMClient(database))
            run_id = web.create_run(workflow, {"value": 2}, 'tester',
                                    [("notes.txt", b"hello", "text/plain")],
                                    request_auth={"origin": "https://example.test"})
            self.assertEqual(web.get_run(run_id)['status'], 'queued')
            captured = []
            job = WorkflowService(ORMClient(database))
            row = job.claim_async_run()
            self.assertEqual(row['run_id'], run_id)
            self.assertIsNone(WorkflowService(ORMClient(database)).claim_async_run())
            with patch.object(job, '_run_in_worker', side_effect=lambda *args: captured.append(args)):
                job.execute_async_run(row)
            self.assertEqual(captured[0][0]['id'], 7)
            self.assertEqual(captured[0][2]['value'], 2)
            self.assertEqual(captured[0][3], {captured[0][2]['files'][0]['file_id']: b'hello'})
            self.assertEqual(captured[0][4], {"origin": "https://example.test"})
            self.assertFalse(job._runtime_input_dir(run_id).exists())

    def test_web_cancellation_reaches_job_and_does_not_replay_external_effect(self):
        import asyncio
        import threading
        from concurrent.futures import ThreadPoolExecutor
        from datetime import datetime
        from sqlalchemy import insert
        from client.orm_client import ORMClient
        from models.workflow.entities import WorkflowRun

        workflow = {"id": 7, "definition": workflow_service_test.WorkflowServiceTest().valid_definition()}
        run_id = "cross-worker-cancel"
        started, stopped = threading.Event(), threading.Event()
        side_effects = []
        with isolated_storage() as (database, _redis), tempfile.TemporaryDirectory() as directory, \
                patch.object(config, 'WORKFLOW_RUN_DIR', directory):
            job = WorkflowService(ORMClient(database))
            web = WorkflowService(ORMClient(database))
            worker_id = job._ensure_worker_identity()
            job.mysql_client.execute_update(insert(WorkflowRun.__table__).values(
                run_id=run_id, workflow_id=7, status="queued", input_json='{"value":2}',
                created_by="tester", worker_id=worker_id, heartbeat_at=datetime.now(),
            ))

            async def execute_node(node, _context):
                if node["id"] == "yes":
                    side_effects.append("external request accepted")
                    started.set()
                    try:
                        await asyncio.Event().wait()
                    except asyncio.CancelledError:
                        stopped.set()
                        raise
                return {"value": True}

            job._execute_node = execute_node
            with ThreadPoolExecutor(max_workers=1) as executor:
                running = executor.submit(job._run_in_worker, workflow, run_id, {"value": 2})
                self.assertTrue(started.wait(3), "Job did not reach the external side effect")
                self.assertEqual(web.request_run_cancellation(7, run_id)["status"], "cancelling")
                running.result(timeout=5)

            result = job.get_run(run_id)
            self.assertTrue(stopped.is_set())
            self.assertEqual(side_effects, ["external request accepted"])
            self.assertEqual(result["status"], "cancelled")
            self.assertEqual([item["node_id"] for item in result["output"]["trace"]], ["start", "check", "yes"])
            self.assertEqual(result["output"]["trace"][-1]["status"], "cancelled")


if __name__ == '__main__':
    unittest.main()

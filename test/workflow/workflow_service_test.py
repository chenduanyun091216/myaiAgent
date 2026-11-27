from test.storage.statements import record_statement
import asyncio
import json
import threading
import unittest
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from config import config

from models.workflow.service import (
    WorkflowService,
    WorkflowExecutionError,
    WorkflowValidationError,
    _chart_svg,
    validate_definition,
    validate_read_only_sql,
)


class WorkflowServiceTest(unittest.TestCase):
    def valid_definition(self):
        return {
            "version": 1,
            "nodes": [
                {"id": "start", "type": "start", "name": "开始"},
                {"id": "check", "type": "condition", "config": {"left": "{{ input.value }}", "operator": "gt", "right": 1}},
                {"id": "yes", "type": "python", "config": {"code": "output = {'answer': input_data['input']['value'] + 1}"}},
                {"id": "no", "type": "python", "config": {"code": "output = '未通过'"}},
                {"id": "end", "type": "end", "config": {"output": "{{ nodes.yes.output }}"}},
            ],
            "edges": [
                {"source": "start", "target": "check"},
                {"source": "check", "target": "yes", "when": "true"},
                {"source": "check", "target": "no", "when": "false"},
                {"source": "yes", "target": "end"},
                {"source": "no", "target": "end"},
            ],
        }

    def test_validate_definition_rejects_cycles_and_unreachable_nodes(self):
        definition = self.valid_definition()
        definition["edges"].append({"source": "end", "target": "start"})
        with self.assertRaises(WorkflowValidationError):
            validate_definition(definition)

        definition = self.valid_definition()
        definition["nodes"].append({"id": "unused", "type": "python"})
        with self.assertRaises(WorkflowValidationError):
            validate_definition(definition)

    def test_condition_and_branch_route_without_eval(self):
        context = {"input": {"value": 2}, "nodes": {}}
        self.assertTrue(WorkflowService._evaluate_condition({"left": "{{ input.value }}", "operator": "gt", "right": 1}, context))
        edges = [
            {"source": "condition", "target": "yes", "when": "true"},
            {"source": "condition", "target": "no", "when": "false"},
        ]
        self.assertEqual(WorkflowService._next_edges({"id": "condition", "type": "condition"}, {"value": True}, edges), [0])

    def test_python_node_uses_local_executor_and_returns_json(self):
        with patch("common_tools.service.CommonToolsService") as sandbox_cls:
            sandbox_cls.return_value.run_python.return_value = {
                "output": {"answer": 3}, "stdout": "",
            }
            result = WorkflowService._run_python(
                "output = {'answer': input_data['input']['value'] + 1}",
                {"input": {"value": 2}, "nodes": {}},
            )
        self.assertEqual(result["value"], {"answer": 3})
        sandbox_code = sandbox_cls.return_value.run_python.call_args.args[0]
        self.assertIn("input_data", sandbox_code)
        self.assertIn("__jxai_entry", sandbox_code)
        self.assertEqual(sandbox_cls.return_value.run_python.call_args.kwargs["validation_code"], "output = {'answer': input_data['input']['value'] + 1}")

    def test_python_node_executes_with_the_service_interpreter(self):
        result = WorkflowService._run_python(
            "def main(value):\n    return {'answer': value + 1}",
            {"params": {"value": 2}, "input": {}, "nodes": {}},
        )
        self.assertEqual(result["answer"], 3)

    def test_python_node_ignores_unrelated_workflow_uploads(self):
        file_id = "a" * 32
        result = WorkflowService._run_python(
            "output = {'ok': True, 'params': inputs}",
            {"input": {"file": {"file_id": file_id, "filename": "notes.txt"}}, "params": {}, "nodes": {}},
            runtime_files={file_id: b"private bytes"},
        )
        self.assertEqual(result["value"], {"ok": True, "params": {}})

    def test_python_node_can_transform_json_with_file_metadata(self):
        file_id = "a" * 32
        result = WorkflowService._run_python(
            "output = {'name': inputs['attachment']['filename'], 'id': inputs['attachment']['file_id']}",
            {"input": {}, "params": {"attachment": {"file_id": file_id, "filename": "notes.txt"}}, "nodes": {}},
            runtime_files={file_id: b"private bytes"},
        )
        self.assertEqual(result["value"], {"name": "notes.txt", "id": file_id})

    def test_parse_node_reads_ephemeral_upload_bytes(self):
        service = WorkflowService.__new__(WorkflowService)
        service.file_storage = None
        file_id = "b" * 32
        with patch("models.workflow.nodes.parse_document", return_value=([{"document": "text"}], "text")) as parse:
            result = asyncio.run(service._parse_file(
                {"file": "{{ input.file }}"},
                {"input": {"file": {"file_id": file_id, "filename": "notes.txt"}},
                 "runtime_files": {file_id: b"private bytes"}},
            ))
        parse.assert_called_once_with("notes.txt", b"private bytes", ocr_scanned_pdf=True)
        self.assertEqual(result["text"], "text")

    def test_start_and_end_nodes_map_rich_io_schema(self):
        service = WorkflowService.__new__(WorkflowService)
        context = {
            "input": {"question": "请分析", "files": [{"filename": "a.pdf", "path": "/run/a.pdf"}]},
            "nodes": {"llm": {"value": "分析结果"}},
        }
        start = asyncio.run(service._execute_node({"id": "start", "type": "start", "config": {}}, context))
        self.assertEqual(start["value"]["rawQuery"], "请分析")
        self.assertEqual(start["value"]["fileNames"], ["a.pdf"])
        self.assertEqual(context["input"]["rawQuery"], "请分析")
        end = asyncio.run(service._execute_node({
            "id": "end",
            "type": "end",
            "config": {
                "response_mode": "object",
                "output_params": [{"name": "answer", "type": "String", "source": "{{ nodes.llm.value }}"}],
            },
        }, context))
        self.assertEqual(end["value"], {"answer": "分析结果"})

    def test_document_node_retains_content_and_renders_binary_only_when_requested(self):
        service = WorkflowService.__new__(WorkflowService)
        service.file_storage = None
        with tempfile.TemporaryDirectory() as directory, patch("models.workflow.nodes.config.WORKFLOW_RUN_DIR", directory):
            run_id = "a" * 32
            result = service._generate_document(
                {"format": "markdown", "filename": "结果", "content": "生成内容"},
                {"input": {}, "nodes": {}, "run": {"id": run_id, "workflow_id": 1}},
            )
            self.assertEqual(result["kind"], "generated_file")
            self.assertEqual(result["filename"], "output.md")
            self.assertNotIn("file_id", result)
            self.assertNotIn("content_base64", result)
            self.assertEqual(result["content"], "生成内容")
            self.assertNotIn("storage_filename", result)
            self.assertIn(f"/runs/{run_id}/files/{result['artifact_id']}", result["download_url"])
            self.assertEqual(list(Path(directory).iterdir()), [])
            self.assertEqual(service.render_document_artifact(result), "生成内容".encode())

    def test_file_upload_runs_asynchronously_without_persisting_input_bytes(self):
        class FakeMySQL:
            last_error = None

            @staticmethod
            def execute_update(*_args):
                return 1

        captured = {}

        class FakeExecutor:
            def submit(self, worker, *args):
                captured.update(worker=worker, args=args)

        with patch.object(WorkflowService, "_executor", None), patch(
            "models.workflow.service.ThreadPoolExecutor", return_value=FakeExecutor()
        ):
            service = WorkflowService(FakeMySQL())
            run_id = service.create_run(
                {"id": 7, "definition": self.valid_definition()},
                {"value": 1}, "tester", [("notes.txt", b"hello", "text/plain")],
            )
            worker, args = captured["worker"], captured["args"]
            self.assertEqual(args[1], run_id)
            self.assertEqual(args[3][args[2]["files"][0]["file_id"]], b"hello")
            file_item = args[2]["files"][0]
            self.assertEqual(file_item["filename"], "notes.txt")
            self.assertRegex(file_item["file_id"], r"^[a-f0-9]{32}$")
            self.assertIs(worker.__self__, service)

    def test_create_run_rejects_full_queue_and_releases_capacity_on_completion(self):
        from concurrent.futures import Future

        class FakeMySQL:
            last_error = None
            writes = 0

            def execute_update(self, *_args):
                self.writes += 1
                return 1

        class FakeExecutor:
            def __init__(self):
                self.futures = []

            def submit(self, *_args):
                future = Future()
                self.futures.append(future)
                return future

        executor = FakeExecutor()
        service = WorkflowService(FakeMySQL())
        workflow = {"id": 7, "definition": self.valid_definition()}
        with patch.object(WorkflowService, "_executor", executor), \
                patch.object(config, "WORKFLOW_MAX_PENDING_RUNS", 1, create=True), \
                patch.object(config, "WORKFLOW_MAX_QUEUED_FILE_BYTES", 4, create=True):
            first = service.create_run(workflow, {}, "tester", [("a.txt", b"abc", "text/plain")])
            self.assertTrue(first)
            with self.assertRaisesRegex(WorkflowExecutionError, "繁忙"):
                service.create_run(workflow, {}, "tester", [("b.txt", b"abc", "text/plain")])
            self.assertEqual(service.mysql_client.writes, 1)
            executor.futures[0].set_result(None)
            second = service.create_run(workflow, {}, "tester", [("b.txt", b"abc", "text/plain")])
            self.assertTrue(second)
            executor.futures[1].set_exception(RuntimeError("worker failed"))
            self.assertEqual(WorkflowService._pending_runs, 0)

    def test_create_run_keeps_existing_admission_when_limits_disabled(self):
        from concurrent.futures import Future

        class FakeMySQL:
            last_error = None

            @staticmethod
            def execute_update(*_args):
                return 1

        class FakeExecutor:
            def __init__(self):
                self.futures = []

            def submit(self, *_args):
                future = Future()
                self.futures.append(future)
                return future

        executor = FakeExecutor()
        service = WorkflowService(FakeMySQL())
        workflow = {"id": 7, "definition": self.valid_definition()}
        with patch.object(WorkflowService, "_executor", executor), \
                patch.object(config, "WORKFLOW_MAX_PENDING_RUNS", 0), \
                patch.object(config, "WORKFLOW_MAX_QUEUED_FILE_BYTES", 0):
            for _ in range(3):
                self.assertTrue(service.create_run(workflow, {}, "tester", [("a.txt", b"abc", "text/plain")]))
            for future in executor.futures:
                future.set_result(None)
        self.assertEqual(WorkflowService._pending_runs, 0)

    def test_create_run_limits_total_queued_upload_bytes(self):
        from concurrent.futures import Future

        class FakeMySQL:
            last_error = None

            @staticmethod
            def execute_update(*_args):
                return 1

        class FakeExecutor:
            def __init__(self):
                self.futures = []

            def submit(self, *_args):
                future = Future()
                self.futures.append(future)
                return future

        executor = FakeExecutor()
        service = WorkflowService(FakeMySQL())
        workflow = {"id": 7, "definition": self.valid_definition()}
        with patch.object(WorkflowService, "_executor", executor), \
                patch.object(config, "WORKFLOW_MAX_PENDING_RUNS", 2), \
                patch.object(config, "WORKFLOW_MAX_QUEUED_FILE_BYTES", 4):
            service.create_run(workflow, {}, "tester", [("a.txt", b"abc", "text/plain")])
            with self.assertRaisesRegex(WorkflowExecutionError, "繁忙"):
                service.create_run(workflow, {}, "tester", [("b.txt", b"abc", "text/plain")])
            executor.futures[0].set_result(None)
            service.create_run(workflow, {}, "tester", [("b.txt", b"abc", "text/plain")])
            executor.futures[1].set_result(None)

    def test_create_run_keeps_request_auth_out_of_persisted_input(self):
        captured = {}

        class FakeMySQL:
            last_error = None

            @staticmethod
            def execute_update(*args):
                captured["insert_args"] = args
                return 1

        workflow = {"id": 7, "definition": {
            "nodes": [{"id": "start", "type": "start"}, {"id": "end", "type": "end"}],
            "edges": [{"source": "start", "target": "end"}],
        }}
        request_auth = {
            "origin": "https://app.example.com",
            "cookie_name": "jxai_manager_session",
            "cookie_value": "manager-session",
        }
        service = WorkflowService(FakeMySQL())
        service.get_run = lambda _run_id: {"status": "succeeded"}
        service._run_in_worker = lambda _workflow, _run_id, input_data, _runtime_files, auth: captured.update(
            input=input_data, request_auth=auth,
        )

        service.create_run(workflow, {}, "tester", synchronous=True, request_auth=request_auth)

        persisted_input = captured["insert_args"][1][2]
        self.assertNotIn("manager-session", persisted_input)
        self.assertNotIn("request_auth", persisted_input)
        self.assertEqual(captured["request_auth"], request_auth)

    def test_run_claim_is_conditional_and_rejects_a_second_worker(self):
        from client.orm_client import ORMClient
        from models.workflow.entities import WorkflowRun
        from sqlalchemy import insert
        from test.storage.support import isolated_storage

        with isolated_storage() as (database, _redis):
            orm = ORMClient(database)
            orm.execute_update(insert(WorkflowRun.__table__).values(
                run_id="run-1", workflow_id=7, status="queued", input_json="{}", created_by="tester",
                worker_id="worker-a", heartbeat_at=datetime.now(),
            ))
            first_worker = WorkflowService(orm)
            second_worker = WorkflowService(orm)
            self.assertTrue(first_worker._claim_run("run-1", worker_id="worker-a"))
            self.assertFalse(second_worker._claim_run("run-1", worker_id="worker-b"))

            with patch.object(second_worker, "_execute") as execute:
                second_worker._run_in_worker({"id": 7}, "run-1", {})
        execute.assert_not_called()

    def test_stale_workflow_runs_are_failed_without_replay_or_overwrite(self):
        from client.orm_client import ORMClient
        from models.workflow.entities import WorkflowRun
        from sqlalchemy import insert, select
        from test.storage.support import isolated_storage

        now = datetime.now()
        stale_at = now - timedelta(minutes=5)
        with isolated_storage() as (database, _redis):
            orm = ORMClient(database)
            for run_id, status, heartbeat_at, worker_id in (
                ("stale-running", "running", stale_at, "dead-worker"),
                ("stale-queued", "queued", stale_at, "dead-worker"),
                ("stale-cancelling", "cancelling", stale_at, "dead-worker"),
                ("active", "running", now, "live-worker"),
            ):
                orm.execute_update(insert(WorkflowRun.__table__).values(
                    run_id=run_id, workflow_id=7, status=status, input_json="{}", created_by="tester",
                    worker_id=worker_id, heartbeat_at=heartbeat_at,
                ))

            service = WorkflowService(orm)
            recovered = service._recover_stale_runs(now=now, lease_seconds=60)

            rows = {row["run_id"]: row for row in orm.execute_query(select(WorkflowRun.__table__))}
            self.assertEqual(recovered, 3)
            self.assertEqual(rows["stale-running"]["status"], "failed")
            self.assertEqual(rows["stale-queued"]["status"], "failed")
            self.assertEqual(rows["stale-cancelling"]["status"], "cancelled")
            self.assertIn("手动重新运行", rows["stale-running"]["error_text"])
            self.assertEqual(rows["active"]["status"], "running")

            # A worker that wakes after recovery cannot replace the terminal failure.
            service._update_run("stale-running", "succeeded", worker_id="dead-worker", output_json={"ok": True})
            self.assertEqual(service.get_run("stale-running")["status"], "failed")

    def test_run_cancellation_is_atomic_for_queued_and_running_records(self):
        from client.orm_client import ORMClient
        from models.workflow.entities import WorkflowRun
        from sqlalchemy import insert
        from test.storage.support import isolated_storage

        with isolated_storage() as (database, _redis):
            orm = ORMClient(database)
            for run_id, status in (("queued-cancel", "queued"), ("running-cancel", "running")):
                orm.execute_update(insert(WorkflowRun.__table__).values(
                    run_id=run_id, workflow_id=7, status=status, input_json="{}", created_by="tester",
                    worker_id="worker-a", heartbeat_at=datetime.now(),
                ))
            service = WorkflowService(orm)
            queued = service.request_run_cancellation(7, "queued-cancel")
            running = service.request_run_cancellation(7, "running-cancel")
            self.assertEqual(queued["status"], "cancelled")
            self.assertIsNotNone(queued["finished_at"])
            self.assertEqual(running["status"], "cancelling")
            self.assertEqual(service.get_run_status("running-cancel"), "cancelling")

    def test_run_elapsed_uses_started_and_finished_timestamps(self):
        from client.orm_client import ORMClient
        from models.workflow.entities import WorkflowRun
        from sqlalchemy import insert
        from test.storage.support import isolated_storage

        started_at = datetime(2026, 10, 20, 12, 0, 0)
        finished_at = started_at + timedelta(seconds=65)
        with isolated_storage() as (database, _redis):
            orm = ORMClient(database)
            orm.execute_update(insert(WorkflowRun.__table__).values(
                run_id="elapsed-run", workflow_id=7, status="succeeded", input_json="{}", created_by="tester",
                started_at=started_at, finished_at=finished_at,
            ))
            run = WorkflowService(orm).get_run("elapsed-run")
            self.assertEqual(run["elapsed_ms"], 65000)

    def test_running_node_reports_live_elapsed_and_completed_node_keeps_final_duration(self):
        from client.orm_client import ORMClient
        from models.workflow.entities import WorkflowRun
        from sqlalchemy import insert
        from test.storage.support import isolated_storage

        node_started = datetime.now() - timedelta(seconds=2)
        output = {"trace": [
            {"node_id": "active", "status": "running", "started_at": node_started.isoformat()},
            {"node_id": "done", "status": "succeeded", "started_at": node_started.isoformat(), "duration_ms": 1250},
        ]}
        with isolated_storage() as (database, _redis):
            orm = ORMClient(database)
            orm.execute_update(insert(WorkflowRun.__table__).values(
                run_id="live-node-elapsed", workflow_id=7, status="running", input_json="{}",
                output_json=json.dumps(output), created_by="tester", started_at=node_started,
            ))
            trace = WorkflowService(orm).get_run("live-node-elapsed")["output"]["trace"]
            self.assertGreaterEqual(trace[0]["elapsed_ms"], 1500)
            self.assertLess(trace[0]["elapsed_ms"], 5000)
            self.assertNotIn("elapsed_ms", trace[1])
            self.assertEqual(trace[1]["duration_ms"], 1250)

    def test_worker_stops_before_starting_the_next_node_after_cancel_request(self):
        from client.orm_client import ORMClient
        from models.workflow.entities import WorkflowRun
        from sqlalchemy import insert
        from test.storage.support import isolated_storage

        with isolated_storage() as (database, _redis):
            orm = ORMClient(database)
            service = WorkflowService(orm)
            worker_id = service._ensure_worker_identity()
            orm.execute_update(insert(WorkflowRun.__table__).values(
                run_id="worker-cancel", workflow_id=7, status="queued", input_json="{}", created_by="tester",
                worker_id=worker_id, heartbeat_at=datetime.now(),
            ))
            started_nodes = []

            async def execute_node(node, _context):
                started_nodes.append(node["id"])
                if node["id"] == "start":
                    service.request_run_cancellation(7, "worker-cancel")
                return {"value": 1}

            service._execute_node = execute_node
            service._run_in_worker({"id": 7, "definition": self.valid_definition()}, "worker-cancel", {"value": 1})
            run = service.get_run("worker-cancel")
            self.assertEqual(started_nodes, ["start"])
            self.assertEqual(run["status"], "cancelled")
            self.assertEqual(run["output"]["trace"][0]["status"], "succeeded")

    def test_stop_request_cancels_the_active_async_node(self):
        import asyncio
        from concurrent.futures import ThreadPoolExecutor
        from client.orm_client import ORMClient
        from models.workflow.entities import WorkflowRun
        from sqlalchemy import insert
        from test.storage.support import isolated_storage

        with isolated_storage() as (database, _redis):
            orm = ORMClient(database)
            service = WorkflowService(orm)
            worker_id = service._ensure_worker_identity()
            orm.execute_update(insert(WorkflowRun.__table__).values(
                run_id="active-cancel", workflow_id=7, status="queued", input_json="{}", created_by="tester",
                worker_id=worker_id, heartbeat_at=datetime.now(),
            ))
            started = threading.Event()
            stopped = threading.Event()

            async def execute_node(node, _context):
                if node["id"] == "active":
                    started.set()
                    try:
                        await asyncio.Event().wait()
                    except asyncio.CancelledError:
                        stopped.set()
                        raise
                return {"value": True}

            service._execute_node = execute_node
            workflow = {"id": 7, "definition": {
                "nodes": [
                    {"id": "start", "type": "start", "config": {"input_params": []}},
                    {"id": "active", "type": "python", "config": {"code": "pass"}},
                    {"id": "end", "type": "end", "config": {"output": "{{ nodes.active.value }}"}},
                ],
                "edges": [{"source": "start", "target": "active"}, {"source": "active", "target": "end"}],
            }}
            with ThreadPoolExecutor(max_workers=1) as executor:
                task = executor.submit(service._run_in_worker, workflow, "active-cancel", {})
                self.assertTrue(started.wait(2))
                service.request_run_cancellation(7, "active-cancel")
                task.result(timeout=3)
            self.assertTrue(stopped.is_set())
            self.assertEqual(service.get_run("active-cancel")["status"], "cancelled")

    def test_workflow_worker_heartbeat_refreshes_queued_and_running_owned_runs(self):
        from client.orm_client import ORMClient
        from models.workflow.entities import WorkflowRun
        from sqlalchemy import insert, select
        from test.storage.support import isolated_storage

        old = datetime.now() - timedelta(minutes=5)
        with isolated_storage() as (database, _redis):
            orm = ORMClient(database)
            for run_id, status, worker_id in (
                ("queued-owned", "queued", "worker-a"),
                ("running-owned", "running", "worker-a"),
                ("other-worker", "running", "worker-b"),
            ):
                orm.execute_update(insert(WorkflowRun.__table__).values(
                    run_id=run_id, workflow_id=7, status=status, input_json="{}", created_by="tester",
                    worker_id=worker_id, heartbeat_at=old,
                ))

            service = WorkflowService(orm)
            refreshed_at = datetime.now()
            service._heartbeat_runs("worker-a", now=refreshed_at)
            rows = {row["run_id"]: row for row in orm.execute_query(select(WorkflowRun.__table__))}

            self.assertGreaterEqual(rows["queued-owned"]["heartbeat_at"], refreshed_at)
            self.assertGreaterEqual(rows["running-owned"]["heartbeat_at"], refreshed_at)
            self.assertEqual(rows["other-worker"]["heartbeat_at"], old)

    def test_executor_submission_failure_finishes_only_its_queued_run(self):
        from client.orm_client import ORMClient
        from models.workflow.entities import WorkflowRun
        from sqlalchemy import select
        from test.storage.support import isolated_storage

        class BrokenExecutor:
            def submit(self, *_args):
                raise RuntimeError("executor stopped")

        with isolated_storage() as (database, _redis):
            service = WorkflowService(ORMClient(database))
            with patch.object(service, "_start_heartbeat_monitor", return_value="worker-a"), \
                    patch.object(WorkflowService, "_executor", None), \
                    patch("models.workflow.service.ThreadPoolExecutor", return_value=BrokenExecutor()):
                with self.assertRaisesRegex(WorkflowExecutionError, "提交执行任务失败"):
                    service.create_run({"id": 7, "definition": self.valid_definition()}, {}, "tester")

            row = service.mysql_client.execute_query(select(WorkflowRun.__table__))[-1]
            self.assertEqual(row["status"], "failed")
            self.assertEqual(row["worker_id"], "worker-a")
            self.assertEqual(row["error_text"], "提交执行任务失败")

    def test_recovery_monitor_marks_stale_runs_and_stops_cleanly(self):
        from client.orm_client import ORMClient
        from models.workflow.entities import WorkflowRun
        from sqlalchemy import insert, select
        from test.storage.support import isolated_storage

        recovered = threading.Event()
        stale_at = datetime.now() - timedelta(minutes=5)
        with isolated_storage() as (database, _redis):
            orm = ORMClient(database)
            orm.execute_update(insert(WorkflowRun.__table__).values(
                run_id="monitor-stale", workflow_id=7, status="running", input_json="{}", created_by="tester",
                worker_id="dead-worker", heartbeat_at=stale_at,
            ))
            service = WorkflowService(orm)
            original_recover = service._recover_stale_runs

            def recover_and_signal(*args, **kwargs):
                result = original_recover(*args, **kwargs)
                recovered.set()
                return result

            with patch.object(service, "_recover_stale_runs", side_effect=recover_and_signal), \
                    patch("models.workflow.service.config.WORKFLOW_RUN_HEARTBEAT_INTERVAL", 1), \
                    patch("models.workflow.service.config.WORKFLOW_RUN_LEASE_SECONDS", 3):
                service._start_heartbeat_monitor()
                self.assertTrue(recovered.wait(2), "recovery monitor did not run")
                WorkflowService._stop_heartbeat_monitor()

            row = service.mysql_client.execute_query(select(WorkflowRun.__table__))[0]
            self.assertEqual(row["status"], "failed")
            self.assertIn("手动重新运行", row["error_text"])
            self.assertIsNone(WorkflowService._heartbeat_thread)

    def test_synchronous_workflow_run_claims_and_finishes_with_its_worker(self):
        from client.orm_client import ORMClient
        from models.workflow.entities import WorkflowRun
        from sqlalchemy import select
        from test.storage.support import isolated_storage

        workflow = {"id": 7, "definition": {
            "nodes": [
                {"id": "start", "type": "start", "config": {}},
                {"id": "end", "type": "end", "config": {"output": "{{ input.value }}"}},
            ],
            "edges": [{"source": "start", "target": "end"}],
        }}
        with isolated_storage() as (database, _redis):
            service = WorkflowService(ORMClient(database))
            with patch.object(
                service,
                "_start_heartbeat_monitor",
                return_value=WorkflowService._ensure_worker_identity(),
            ):
                run_id = service.create_run(workflow, {"value": "ready"}, "tester", synchronous=True)
                run = service.get_run(run_id)
                row = service.mysql_client.execute_query(
                    select(WorkflowRun.__table__).where(WorkflowRun.run_id == run_id)
                )[0]
                self.assertEqual(run["status"], "succeeded")
                self.assertEqual(run["output"]["value"], "ready")
                self.assertTrue(row["worker_id"])
                self.assertIsNotNone(row["heartbeat_at"])

    def test_create_run_binds_repeated_uploads_as_a_file_list(self):
        class FakeMySQL:
            last_error = None
            @staticmethod
            def execute_update(*_args): return 1

        workflow = {"id": 8, "definition": {
            "nodes": [
                {"id": "start", "type": "start", "config": {"input_params": [
                    {"name": "images", "type": "File", "required": True},
                ]}},
                {"id": "end", "type": "end", "config": {"output": "{{ nodes.start.images }}"}},
            ],
            "edges": [{"source": "start", "target": "end"}],
        }}
        captured = {}
        with patch.object(WorkflowService, "_executor", None):
            service = WorkflowService(FakeMySQL())
            service.get_run = lambda _run_id: {"status": "succeeded"}
            def capture(_workflow, _run_id, input_data, runtime_files):
                captured.update(input=input_data, runtime_files=runtime_files)
            service._run_in_worker = capture
            service.create_run(workflow, {}, "tester", [
                ("one.png", b"one", "image/png", "images"),
                ("two.png", b"two", "image/png", "images"),
            ], synchronous=True)

        self.assertEqual([item["filename"] for item in captured["input"]["images"]], ["one.png", "two.png"])
        self.assertEqual(len(captured["input"]["files"]), 2)
        self.assertEqual(set(captured["runtime_files"].values()), {b"one", b"two"})

    def test_update_workflow_accepts_noop_update(self):
        class FakeMySQL:
            last_error = None

            def execute_update(self, *_args):
                return 0

            def execute_query(self, *_args):
                return [{
                    "id": 7,
                    "name": "流程",
                    "description": "",
                    "definition_json": json.dumps(WorkflowServiceTest().valid_definition()),
                }]

        workflow = WorkflowService(FakeMySQL()).update_workflow(
            7, "流程", "", WorkflowServiceTest().valid_definition()
        )
        self.assertEqual(workflow["id"], 7)

    def test_publish_workflow_accepts_noop_update(self):
        """重复发布已发布的工作流时 UPDATE 不会改变任何行（affected=0），不能当成失败。"""
        class FakeMySQL:
            last_error = None

            def execute_update(self, *_args):
                return 0

            def execute_query(self, *_args):
                return [{
                    "id": 7,
                    "name": "流程",
                    "api_enabled": 1,
                    "definition_json": json.dumps(WorkflowServiceTest().valid_definition()),
                }]

        WorkflowService(FakeMySQL()).publish_workflow(7)

    def test_unpublish_workflow_accepts_noop_update(self):
        class FakeMySQL:
            last_error = None
            def execute_update(self, *_args):
                return 0
        WorkflowService(FakeMySQL()).unpublish_workflow(7)

    def test_publish_workflow_saves_interface_metadata(self):
        class FakeMySQL:
            last_error = None
            def execute_update(self, sql, params):
                sql, params = record_statement(sql, params)
                self.sql, self.params = sql, params
                return 1
            def execute_query(self, *_args):
                return [{"id": 7, "name": "流程", "api_name": "", "api_method": "POST", "definition_json": json.dumps({
                    "nodes": [
                        {"id": "start", "type": "start", "config": {"input_params": [{"name": "query", "type": "String"}]}},
                        {"id": "end", "type": "end", "config": {"output": "{{ input.query }}"}},
                    ],
                    "edges": [{"source": "start", "target": "end"}],
                })}]
        database = FakeMySQL()
        WorkflowService(database).publish_workflow(7, "查询 API", "GET", "按条件查询")
        self.assertEqual(database.params, ("查询 API", "GET", "按条件查询", 7))

    def test_publish_workflow_rejects_get_with_file_input(self):
        class FakeMySQL:
            last_error = None
            def execute_update(self, *_args): return 1
            def execute_query(self, *_args):
                return [{"id": 7, "name": "流程", "definition_json": json.dumps({
                    "nodes": [
                        {"id": "start", "type": "start", "config": {"input_params": [{"name": "file", "type": "File"}]}},
                        {"id": "end", "type": "end", "config": {"output": "{{ input.file }}"}},
                    ], "edges": [{"source": "start", "target": "end"}],
                })}]
        with self.assertRaisesRegex(WorkflowValidationError, "仅支持 POST"):
            WorkflowService(FakeMySQL()).publish_workflow(7, "上传", "GET")

    def test_read_only_sql_guard_and_svg_chart(self):
        self.assertEqual(validate_read_only_sql("SELECT id FROM users"), "SELECT id FROM users")
        self.assertEqual(validate_read_only_sql("SELECT 'DELETE' AS action"), "SELECT 'DELETE' AS action")
        for sql in ("UPDATE users SET name='x'", "SELECT 1; DELETE FROM users", "SELECT 1 -- comment"):
            with self.assertRaises(WorkflowValidationError):
                validate_read_only_sql(sql)
        svg = _chart_svg({"labels": ["A", "B"], "values": [1, 2]})
        self.assertTrue(svg.startswith("<svg "))
        self.assertIn("A", svg)


if __name__ == "__main__":
    unittest.main()

"""Simple persisted workflow definitions and asynchronous execution."""

from models.workflow.entities import Workflow, WorkflowRun, WorkflowQueueGate
from models.wichat.memory import AbaoMemoryService

import json
import logging
import os
import shutil
import tempfile
import threading
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import httpx

from client.llm_client import get_llm_client
from client.orm_client import ORMClient
from models.files.storage import FileStorageService
from config import config
from models.workflow.contracts import (
    NODE_OUTPUTS,
    WorkflowExecutionError,
    WorkflowCapacityError,
    WorkflowValidationError,
    validate_inputs,
)
from models.workflow.values import json_safe, json_text, render_value
from models.workflow.artifacts import chart_svg, safe_filename
from models.workflow.definition import retired_ocr_issues, validate_definition, validate_read_only_sql
from models.workflow.execution import WorkflowExecutionMixin
from models.workflow.nodes import WorkflowNodeMixin

# Keep the old private helper name available to callers and legacy definitions.

from sqlalchemy import select, insert, update, delete, bindparam, func

WorkflowRun_table = WorkflowRun.__table__
Workflow_table = Workflow.__table__

_json_text = json_text
_safe_filename = safe_filename
_chart_svg = chart_svg
logger = logging.getLogger(__name__)


class WorkflowService(WorkflowExecutionMixin, WorkflowNodeMixin):
    _executor = None
    _executor_lock = threading.Lock()
    _capacity_lock = threading.Lock()
    _pending_runs = 0
    _pending_file_bytes = 0
    _worker_guard = threading.RLock()
    _worker_pid = None
    _worker_id = None
    _heartbeat_thread = None
    _heartbeat_stop_event = None

    def __init__(self, mysql_client=None):
        self.mysql_client = mysql_client or ORMClient()
        self._file_storage = None

    @property
    def file_storage(self):
        if self._file_storage is None:
            self._file_storage = FileStorageService(self.mysql_client)
        return self._file_storage

    @file_storage.setter
    def file_storage(self, service):
        self._file_storage = service

    @classmethod
    def _reserve_capacity(cls, file_bytes):
        with cls._capacity_lock:
            if ((config.WORKFLOW_MAX_PENDING_RUNS > 0 and cls._pending_runs >= config.WORKFLOW_MAX_PENDING_RUNS)
                    or (config.WORKFLOW_MAX_QUEUED_FILE_BYTES > 0
                        and cls._pending_file_bytes + file_bytes > config.WORKFLOW_MAX_QUEUED_FILE_BYTES)):
                raise WorkflowCapacityError("工作流任务繁忙，请稍后重试")
            cls._pending_runs += 1
            cls._pending_file_bytes += file_bytes

    @classmethod
    def _release_capacity(cls, file_bytes):
        with cls._capacity_lock:
            cls._pending_runs -= 1
            cls._pending_file_bytes -= file_bytes

    @classmethod
    def shutdown_executor(cls):
        with cls._executor_lock:
            executor = cls._executor
            cls._executor = None
        try:
            if executor is not None:
                executor.shutdown(wait=True)
        finally:
            cls._stop_heartbeat_monitor()

    @classmethod
    def _ensure_worker_identity(cls):
        pid = os.getpid()
        with cls._worker_guard:
            if cls._worker_pid != pid:
                cls._worker_pid = pid
                cls._worker_id = uuid.uuid4().hex
                cls._heartbeat_thread = None
                cls._heartbeat_stop_event = None
                cls._pending_runs = 0
                cls._pending_file_bytes = 0
            if not cls._worker_id:
                cls._worker_id = uuid.uuid4().hex
            return cls._worker_id

    @classmethod
    def start_recovery_monitor(cls):
        cls()._start_heartbeat_monitor()

    def _start_heartbeat_monitor(self):
        worker_id = type(self)._ensure_worker_identity()
        if not isinstance(self.mysql_client, ORMClient):
            return worker_id
        cls = type(self)
        with cls._worker_guard:
            if cls._heartbeat_thread is not None and cls._heartbeat_thread.is_alive():
                return worker_id
            stop_event = threading.Event()
            thread = threading.Thread(
                target=cls._heartbeat_loop,
                args=(self, worker_id, stop_event),
                name="jxai-workflow-heartbeat",
                daemon=True,
            )
            cls._heartbeat_stop_event = stop_event
            cls._heartbeat_thread = thread
            try:
                thread.start()
            except Exception:
                cls._heartbeat_stop_event = None
                cls._heartbeat_thread = None
                raise
        return worker_id

    @classmethod
    def _heartbeat_loop(cls, service, worker_id, stop_event):
        interval = max(1, int(config.WORKFLOW_RUN_HEARTBEAT_INTERVAL))
        while not stop_event.is_set():
            try:
                service._heartbeat_runs(worker_id)
                service._recover_stale_runs()
            except Exception:
                logger.exception("刷新工作流运行心跳失败")
            stop_event.wait(interval)

    @classmethod
    def _stop_heartbeat_monitor(cls):
        with cls._worker_guard:
            stop_event = cls._heartbeat_stop_event
            thread = cls._heartbeat_thread
            if stop_event is not None:
                stop_event.set()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=max(5, int(config.WORKFLOW_RUN_HEARTBEAT_INTERVAL) + 5))
        with cls._worker_guard:
            if cls._heartbeat_thread is thread and (thread is None or not thread.is_alive()):
                cls._heartbeat_thread = None
                cls._heartbeat_stop_event = None
            elif thread is not None and thread.is_alive():
                logger.warning("工作流心跳线程未在关闭期限内退出")

    def _heartbeat_runs(self, worker_id, now=None):
        now = now or datetime.now()
        return self.mysql_client.execute_update(
            update(WorkflowRun_table)
            .where(
                (WorkflowRun_table.c.worker_id == worker_id)
                & WorkflowRun_table.c.status.in_(("queued", "running", "cancelling"))
            )
            .values(heartbeat_at=now)
        )

    def _recover_stale_runs(self, now=None, lease_seconds=None):
        now = now or datetime.now()
        if lease_seconds is None:
            heartbeat_interval = max(1, int(config.WORKFLOW_RUN_HEARTBEAT_INTERVAL))
            lease_seconds = max(heartbeat_interval * 3, int(config.WORKFLOW_RUN_LEASE_SECONDS))
        lease_seconds = max(1, int(lease_seconds))
        cutoff = now - timedelta(seconds=lease_seconds)
        failed = 0
        stale = self.mysql_client.execute_query(select(WorkflowRun_table.c.run_id).where(
            WorkflowRun_table.c.status.in_(("queued", "running"))
            & WorkflowRun_table.c.heartbeat_at.is_not(None)
            & (WorkflowRun_table.c.heartbeat_at <= cutoff))) or []
        for item in stale:
            with self.mysql_client.transaction():
                changed = self.mysql_client.execute_update(update(WorkflowRun_table).where(
                    WorkflowRun_table.c.run_id == item['run_id'],
                    WorkflowRun_table.c.status.in_(("queued", "running")),
                    WorkflowRun_table.c.heartbeat_at <= cutoff).values(
                        status="failed", error_text="工作进程心跳超时，运行已标记失败；请手动重新运行", finished_at=now))
                if changed:
                    failed += changed
                    self._queue_abao_failure(self.mysql_client._local.session, item['run_id'], "工作进程心跳超时")
        cancelled = self.mysql_client.execute_update(
            update(WorkflowRun_table)
            .where(
                (WorkflowRun_table.c.status == "cancelling")
                & WorkflowRun_table.c.heartbeat_at.is_not(None)
                & (WorkflowRun_table.c.heartbeat_at <= cutoff)
            )
            .values(status="cancelled", finished_at=now)
        )
        return failed + cancelled

    async def _execute_node_body(self, node, context, request_auth=None):
        # Keep the historical service-module patch point available to tests and integrations.
        from models.workflow import execution as execution_module
        execution_module.get_llm_client = get_llm_client
        if request_auth:
            return await super()._execute_node_body(node, context, request_auth)
        return await super()._execute_node_body(node, context)

    async def _run_http(self, cfg, context, request_auth=None):
        # httpx used to be imported by this module; synchronize the extracted node module.
        from models.workflow import nodes as nodes_module
        nodes_module.httpx = httpx
        if request_auth:
            return await super()._run_http(cfg, context, request_auth)
        return await super()._run_http(cfg, context)

    def init_tables(self):
        if not self.mysql_client.ensure_table_exists(Workflow, WorkflowRun):
            raise RuntimeError("初始化业务表失败")

    def list_workflows(self, username=None, is_admin=False):
        statement = select(*(column for column in Workflow_table.c if column.name != 'definition_json'))
        if not is_admin:
            statement = statement.where(Workflow_table.c.created_by == username)
        return [json_safe(row) for row in (self.mysql_client.execute_query(statement.order_by(Workflow_table.c.updated_at.desc(), Workflow_table.c.id.desc())) or [])]

    def get_workflow(self, workflow_id):
        rows = self.mysql_client.execute_query(
            select(*Workflow_table.c).select_from(Workflow_table).where((Workflow_table.c.id == bindparam('p0'))).limit(1), (int(workflow_id),)
        ) or []
        if not rows:
            return None
        row = json_safe(rows[0])
        try:
            row["definition"] = json.loads(row.pop("definition_json"))
            if issues := retired_ocr_issues(row["definition"]):
                row.update(api_enabled=False, migration_issues=issues)
        except (TypeError, json.JSONDecodeError) as exc:
            raise WorkflowValidationError("工作流定义损坏") from exc
        return row

    @staticmethod
    def can_edit(workflow, user):
        return bool(user and (user.get("is_admin") or workflow.get("created_by") == user.get("username")))

    def create_workflow(self, name, description, definition, username):
        normalized = validate_definition(definition, runnable=False)
        name = str(name or "").strip()
        if not name or len(name) > 120:
            raise WorkflowValidationError("工作流名称不能为空且不能超过 120 个字符")
        inserted = self.mysql_client.execute_insert(
            insert(Workflow_table).values(name=bindparam('p0'), description=bindparam('p1'), definition_json=bindparam('p2'), created_by=bindparam('p3')),
            (name, str(description or "")[:500], _json_text(normalized), username),
        )
        if not inserted:
            raise RuntimeError(f"创建工作流失败: {self.mysql_client.last_error}")
        return self.get_workflow(inserted)

    def update_workflow(self, workflow_id, name, description, definition):
        normalized = validate_definition(definition, runnable=False)
        name = str(name or "").strip()
        if not name or len(name) > 120:
            raise WorkflowValidationError("工作流名称不能为空且不能超过 120 个字符")
        migration_state = {'api_enabled': 0} if retired_ocr_issues(normalized) else {}
        updated = self.mysql_client.execute_update(
            update(Workflow_table).values(name=bindparam('p0'), description=bindparam('p1'), definition_json=bindparam('p2'), **migration_state).where((Workflow_table.c.id == bindparam('p3'))),
            (name, str(description or "")[:500], _json_text(normalized), int(workflow_id)),
        )
        if not updated and self.mysql_client.last_error:
            raise RuntimeError(f"保存工作流失败: {self.mysql_client.last_error}")
        workflow = self.get_workflow(workflow_id)
        if workflow is None:
            raise RuntimeError("保存工作流失败: 工作流不存在")
        return workflow

    def delete_workflow(self, workflow_id):
        deleted = self.mysql_client.execute_update(delete(Workflow_table).where((Workflow_table.c.id == bindparam('p0'))), (int(workflow_id),)) > 0
        if deleted and callable(getattr(type(self.mysql_client), "execute_query", None)):
            self.file_storage.delete_by_workflow(int(workflow_id))
            self.mysql_client.execute_update(delete(WorkflowRun_table).where((WorkflowRun_table.c.workflow_id == bindparam('p0'))), (int(workflow_id),))
        return deleted

    def publish_workflow(self, workflow_id, api_name=None, api_method=None, api_description=None):
        """发布工作流 API 并保存其对外接口信息。"""
        workflow = self.get_workflow(workflow_id)
        validate_definition(workflow["definition"])
        api_name = str(api_name if api_name is not None else (workflow.get("api_name") or workflow["name"])).strip()
        api_method = str(api_method if api_method is not None else (workflow.get("api_method") or "POST")).upper()
        api_description = str(api_description if api_description is not None else (workflow.get("api_description") or workflow.get("description") or "")).strip()
        if not api_name or len(api_name) > 120:
            raise WorkflowValidationError("接口名称不能为空且不能超过 120 个字符")
        if api_method not in {"GET", "POST"}:
            raise WorkflowValidationError("请求方式仅支持 GET 或 POST")
        start = next(node for node in workflow["definition"]["nodes"] if node["type"] == "start")
        if api_method == "GET" and any(spec.get("type") in {"file", "image", "File"} for spec in start.get("config", {}).get("input_params", [])):
            raise WorkflowValidationError("包含文件参数的工作流 API 仅支持 POST")
        published = self.mysql_client.execute_update(
            update(Workflow_table).values(api_enabled=1, api_name=bindparam('p0'), api_method=bindparam('p1'), api_description=bindparam('p2')).where((Workflow_table.c.id == bindparam('p3'))),
            (api_name, api_method, api_description[:500], int(workflow_id)),
        )
        if not published and self.mysql_client.last_error:
            raise RuntimeError(f"发布工作流 API 失败: {self.mysql_client.last_error}")

    def unpublish_workflow(self, workflow_id):
        unpublished = self.mysql_client.execute_update(
            update(Workflow_table).values(api_enabled=0).where((Workflow_table.c.id == bindparam('p0'))),
            (int(workflow_id),),
        )
        if not unpublished and self.mysql_client.last_error:
            raise RuntimeError(f"撤销工作流 API 发布失败: {self.mysql_client.last_error}")

    def create_run(self, workflow, input_data, username, uploads=None, synchronous=False, request_auth=None):
        definition = validate_definition(workflow["definition"])
        if not isinstance(input_data, dict):
            raise WorkflowValidationError("工作流 input 必须是参数对象")
        uploads = tuple(uploads or ())
        file_bytes = sum(len(upload[1]) for upload in uploads)
        start = next(node for node in definition["nodes"] if node["type"] == "start")
        run_id = uuid.uuid4().hex
        worker_id = type(self)._ensure_worker_identity()
        input_data = json_safe(input_data if isinstance(input_data, dict) else {"value": input_data})
        input_data["_created_by"] = str(username or "api")
        runtime_files = {}
        external_async = os.getenv('MYAI_PROCESS_ROLE') == 'web' and not synchronous
        if not external_async:
            type(self)._reserve_capacity(file_bytes)
        try:
            file_items = []
            file_bindings = {}
            for upload in uploads or ():
                filename, data, media_type = upload[:3]
                field_name = upload[3] if len(upload) > 3 else None
                file_id = uuid.uuid4().hex
                item = {"file_id": file_id, "filename": str(filename or "upload.bin"),
                        "media_type": str(media_type or "application/octet-stream"), "size_bytes": len(data)}
                runtime_files[file_id] = bytes(data)
                file_items.append(item)
                if field_name:
                    file_bindings.setdefault(field_name, []).append(item)
            if file_items:
                input_data["files"] = file_items
                file_specs = [spec for spec in start["config"].get("input_params", []) if spec.get("type") in {"file", "image", "File"}]
                for spec in file_specs:
                    if spec["name"] in file_bindings:
                        bound_files = file_bindings[spec["name"]]
                        input_data[spec["name"]] = bound_files[0] if len(bound_files) == 1 else bound_files
                    elif len(file_specs) == 1 and file_items and set(file_bindings) <= {"files"}:
                        input_data[spec["name"]] = file_items[0] if len(file_items) == 1 else file_items
                input_data.update({
                    key: items[0] if len(items) == 1 else items
                    for key, items in file_bindings.items() if key != "files"
                })
            input_data = validate_inputs(start["config"].get("input_params", []), input_data)
            if external_async:
                self._save_runtime_inputs(run_id, runtime_files)
                worker_id = None
                heartbeat_at = None
            else:
                worker_id = self._start_heartbeat_monitor()
                heartbeat_at = datetime.now()
            statement = insert(WorkflowRun_table).values(
                run_id=bindparam('p0'), workflow_id=bindparam('p1'), status='queued',
                input_json=bindparam('p2'), created_by=bindparam('p3'), worker_id=bindparam('p4'),
                heartbeat_at=bindparam('p5'), workflow_snapshot_json=bindparam('p6'),
                request_auth_json=bindparam('p7'), queued_file_bytes=file_bytes,
            )
            params = (run_id, workflow["id"], _json_text(input_data), username, worker_id, heartbeat_at,
                      _json_text(workflow) if external_async else None,
                      _json_text(request_auth) if external_async and request_auth else None)
            if external_async:
                with self.mysql_client.transaction():
                    self._check_global_capacity(file_bytes)
                    inserted = self.mysql_client.execute_update(statement, params)
                    if not inserted:
                        raise RuntimeError(f"创建工作流运行记录失败: {self.mysql_client.last_error}")
            else:
                inserted = self.mysql_client.execute_update(statement, params)
                if not inserted:
                    raise RuntimeError(f"创建工作流运行记录失败: {self.mysql_client.last_error}")
        except Exception:
            if not external_async:
                type(self)._release_capacity(file_bytes)
            if external_async:
                self._remove_runtime_inputs(run_id)
            raise
        if external_async:
            return run_id
        if synchronous:
            try:
                if request_auth:
                    self._run_in_worker(workflow, run_id, input_data, runtime_files, request_auth)
                else:
                    self._run_in_worker(workflow, run_id, input_data, runtime_files)
            finally:
                type(self)._release_capacity(file_bytes)
            run = self.get_run(run_id)
            if run and run.get("status") == "failed":
                raise WorkflowExecutionError(run.get("error") or "工作流执行失败")
            return run_id
        try:
            with self._executor_lock:
                if self._executor is None:
                    type(self)._executor = ThreadPoolExecutor(max_workers=max(1, int(config.WORKFLOW_MAX_CONCURRENCY)))
                if request_auth:
                    future = self._executor.submit(self._run_in_worker, workflow, run_id, input_data, runtime_files, request_auth)
                else:
                    future = self._executor.submit(self._run_in_worker, workflow, run_id, input_data, runtime_files)
        except Exception as exc:
            type(self)._release_capacity(file_bytes)
            self._fail_queued_run(run_id, worker_id, "提交执行任务失败")
            raise WorkflowExecutionError("提交执行任务失败，请重试") from exc
        if isinstance(future, Future):
            future.add_done_callback(lambda _future, cls=type(self): cls._release_capacity(file_bytes))
        else:
            type(self)._release_capacity(file_bytes)
        return run_id

    def list_runs(self, workflow_id):
        return [json_safe(row) for row in (self.mysql_client.execute_query(
            select(WorkflowRun_table.c.run_id, WorkflowRun_table.c.workflow_id, WorkflowRun_table.c.status, WorkflowRun_table.c.current_node, WorkflowRun_table.c.created_by, WorkflowRun_table.c.created_at, WorkflowRun_table.c.finished_at).select_from(WorkflowRun_table).where((WorkflowRun_table.c.workflow_id == bindparam('p0'))).order_by(WorkflowRun_table.c.created_at.desc(), WorkflowRun_table.c.run_id.desc()).limit(30),
            (int(workflow_id),),
        ) or [])]

    def get_run(self, run_id):
        rows = self.mysql_client.execute_query(
            select(WorkflowRun_table.c.run_id, WorkflowRun_table.c.workflow_id, WorkflowRun_table.c.status, WorkflowRun_table.c.input_json, WorkflowRun_table.c.output_json, WorkflowRun_table.c.error_text, WorkflowRun_table.c.current_node, WorkflowRun_table.c.created_by, WorkflowRun_table.c.created_at, WorkflowRun_table.c.started_at, WorkflowRun_table.c.finished_at).select_from(WorkflowRun_table).where((WorkflowRun_table.c.run_id == bindparam('p0'))).limit(1),
            (str(run_id),),
        ) or []
        if not rows:
            return None
        row = json_safe(rows[0])
        started_at = row.get("started_at")
        finished_at = row.get("finished_at")
        if started_at:
            try:
                started_at = started_at if isinstance(started_at, datetime) else datetime.fromisoformat(str(started_at))
                finished_at = finished_at if isinstance(finished_at, datetime) else datetime.fromisoformat(str(finished_at)) if finished_at else datetime.now()
                row["elapsed_ms"] = max(0, int((finished_at - started_at).total_seconds() * 1000))
            except (TypeError, ValueError):
                row["elapsed_ms"] = None
        for key in ("input_json", "output_json"):
            raw = row.pop(key, None)
            if raw:
                try:
                    row[key.removesuffix("_json")] = json.loads(raw)
                except (TypeError, json.JSONDecodeError):
                    row[key.removesuffix("_json")] = raw
            else:
                row[key.removesuffix("_json")] = None
        output = row.get("output")
        trace = output.get("trace") if isinstance(output, dict) else None
        for entry in trace if isinstance(trace, list) else []:
            if not isinstance(entry, dict) or entry.get("duration_ms") is not None or entry.get("status") != "running":
                continue
            try:
                node_started = datetime.fromisoformat(str(entry.get("started_at") or ""))
                node_now = datetime.now(node_started.tzinfo) if node_started.tzinfo else datetime.now()
                entry["elapsed_ms"] = max(0, int((node_now - node_started).total_seconds() * 1000))
            except (TypeError, ValueError):
                entry["elapsed_ms"] = None
        if isinstance(row.get("input"), dict):
            row["input"].pop("_run_dir", None)
            row["input"].pop("_created_by", None)
        row["error"] = row.pop("error_text", None)
        return row

    def request_run_cancellation(self, workflow_id, run_id):
        now = datetime.now()
        queued = self.mysql_client.execute_update(
            update(WorkflowRun_table)
            .where(
                (WorkflowRun_table.c.run_id == str(run_id))
                & (WorkflowRun_table.c.workflow_id == int(workflow_id))
                & (WorkflowRun_table.c.status == "queued")
            )
            .values(status="cancelled", finished_at=now)
        )
        if queued:
            self._remove_runtime_inputs(run_id)
            return self.get_run(run_id)
        self.mysql_client.execute_update(
            update(WorkflowRun_table)
            .where(
                (WorkflowRun_table.c.run_id == str(run_id))
                & (WorkflowRun_table.c.workflow_id == int(workflow_id))
                & (WorkflowRun_table.c.status == "running")
            )
            .values(status="cancelling")
        )
        return self.get_run(run_id)

    def get_run_status(self, run_id):
        rows = self.mysql_client.execute_query(
            select(WorkflowRun_table.c.status)
            .where(WorkflowRun_table.c.run_id == str(run_id))
            .limit(1)
        ) or []
        return rows[0].get("status") if rows else None

    def finish_cancelled_run(self, run_id, worker_id=None):
        return self.mysql_client.execute_update(
            update(WorkflowRun_table)
            .where(
                (WorkflowRun_table.c.run_id == str(run_id))
                & (WorkflowRun_table.c.worker_id == (worker_id or type(self)._ensure_worker_identity()))
                & WorkflowRun_table.c.status.in_(("running", "cancelling"))
            )
            .values(status="cancelled", finished_at=datetime.now())
        )

    def record_cancellation_progress(self, run_id, output):
        return self.mysql_client.execute_update(
            update(WorkflowRun_table)
            .where(
                (WorkflowRun_table.c.run_id == str(run_id))
                & (WorkflowRun_table.c.status == "cancelling")
            )
            .values(output_json=_json_text(output), heartbeat_at=datetime.now())
        )

    def _update_run(self, run_id, status, worker_id=None, **fields):
        values = {'status': status}
        for field, value in fields.items():
            if field in {'current_node', 'output_json', 'error_text', 'started_at', 'finished_at'}:
                values[field] = _json_text(value) if field == 'output_json' and value is not None else value
        if status == "running":
            values["heartbeat_at"] = datetime.now()
        statement = update(WorkflowRun_table).where(
            (WorkflowRun_table.c.run_id == run_id)
            & (WorkflowRun_table.c.worker_id == (worker_id or type(self)._ensure_worker_identity()))
            & (WorkflowRun_table.c.status == "running")).values(**values)
        if status != 'failed':
            return self.mysql_client.execute_update(statement)
        with self.mysql_client.transaction():
            changed = self.mysql_client.execute_update(statement)
            if changed:
                self._queue_abao_failure(self.mysql_client._local.session, run_id, fields.get('error_text'))
            return changed

    @staticmethod
    def _queue_abao_failure(session, run_id, reason):
        row = session.execute(select(WorkflowRun_table.c.created_by, Workflow_table.c.name)
            .select_from(WorkflowRun_table.join(Workflow_table, Workflow_table.c.id == WorkflowRun_table.c.workflow_id))
            .where(WorkflowRun_table.c.run_id == str(run_id))).mappings().first()
        if not row or not row['created_by'] or row['created_by'] == 'scheduler':
            return
        AbaoMemoryService.enqueue_in_session(session, f"workflow:{run_id}:failed:{row['created_by']}",
            row['created_by'], 'workflow_failed', {'title': f"工作流失败：{row['name']}",
            'reason': '工作流执行失败，请打开经纬工作流查看运行详情。'})

    def _fail_queued_run(self, run_id, worker_id, error_text):
        with self.mysql_client.transaction():
            changed = self.mysql_client.execute_update(update(WorkflowRun_table)
            .where(
                (WorkflowRun_table.c.run_id == run_id)
                & (WorkflowRun_table.c.worker_id == worker_id)
                & (WorkflowRun_table.c.status == "queued")
            )
            .values(status="failed", error_text=error_text, finished_at=datetime.now()))
            if changed:
                self._queue_abao_failure(self.mysql_client._local.session, run_id, error_text)
            return changed

    def _claim_run(self, run_id, worker_id=None):
        worker_id = worker_id or type(self)._ensure_worker_identity()
        now = datetime.now()
        claimed = self.mysql_client.execute_update(
            update(WorkflowRun_table)
            .where(
                (WorkflowRun_table.c.run_id == run_id)
                & (WorkflowRun_table.c.worker_id == worker_id)
                & (WorkflowRun_table.c.status == 'queued')
            )
            .values(status='running', started_at=now, heartbeat_at=now)
        )
        return claimed == 1

    @staticmethod
    def _runtime_input_dir(run_id):
        return Path(config.WORKFLOW_RUN_DIR).expanduser().resolve() / str(run_id) / '_inputs'

    @classmethod
    def _save_runtime_inputs(cls, run_id, runtime_files):
        if not runtime_files:
            return
        target = cls._runtime_input_dir(run_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = Path(tempfile.mkdtemp(prefix='.inputs-', dir=target.parent))
        try:
            for file_id, data in runtime_files.items():
                (temporary / file_id).write_bytes(data)
            os.replace(temporary, target)
        finally:
            if temporary.exists():
                shutil.rmtree(temporary)

    @classmethod
    def _load_runtime_inputs(cls, run_id):
        directory = cls._runtime_input_dir(run_id)
        return {path.name: path.read_bytes() for path in directory.iterdir()} if directory.exists() else {}

    @classmethod
    def _remove_runtime_inputs(cls, run_id):
        directory = cls._runtime_input_dir(run_id)
        if directory.exists():
            shutil.rmtree(directory)

    def _check_global_capacity(self, file_bytes):
        if config.WORKFLOW_MAX_PENDING_RUNS <= 0 and config.WORKFLOW_MAX_QUEUED_FILE_BYTES <= 0:
            return
        self.mysql_client.insert_missing(WorkflowQueueGate, {'id': 1})
        self.mysql_client.execute_query(select(WorkflowQueueGate.id)
                                        .where(WorkflowQueueGate.id == 1).with_for_update())
        row = self.mysql_client.execute_query(
            select(func.count().label('pending_count'),
                   func.coalesce(func.sum(WorkflowRun.queued_file_bytes), 0).label('file_bytes'))
            .where(WorkflowRun.status.in_(('queued', 'running', 'cancelling')),
                   WorkflowRun.workflow_snapshot_json.is_not(None))
        )[0]
        if ((config.WORKFLOW_MAX_PENDING_RUNS > 0
             and row['pending_count'] >= config.WORKFLOW_MAX_PENDING_RUNS)
                or (config.WORKFLOW_MAX_QUEUED_FILE_BYTES > 0
                    and row['file_bytes'] + file_bytes > config.WORKFLOW_MAX_QUEUED_FILE_BYTES)):
            raise WorkflowCapacityError('工作流任务繁忙，请稍后重试')

    def claim_async_run(self):
        rows = self.mysql_client.execute_query(
            select(WorkflowRun_table.c.run_id, WorkflowRun_table.c.input_json,
                   WorkflowRun_table.c.workflow_snapshot_json, WorkflowRun_table.c.request_auth_json)
            .where((WorkflowRun_table.c.status == 'queued') & WorkflowRun_table.c.worker_id.is_(None))
            .order_by(WorkflowRun_table.c.created_at, WorkflowRun_table.c.run_id).limit(10)
        ) or []
        worker_id = type(self)._ensure_worker_identity()
        for row in rows:
            claimed = self.mysql_client.execute_update(
                update(WorkflowRun_table).where(
                    (WorkflowRun_table.c.run_id == row['run_id'])
                    & (WorkflowRun_table.c.status == 'queued')
                    & WorkflowRun_table.c.worker_id.is_(None)
                ).values(worker_id=worker_id, heartbeat_at=datetime.now())
            )
            if claimed == 1:
                return row
        return None

    def execute_async_run(self, row):
        run_id = row['run_id']
        worker_id = type(self)._ensure_worker_identity()
        try:
            workflow = json.loads(row['workflow_snapshot_json'])
            input_data = json.loads(row['input_json'])
            request_auth = json.loads(row['request_auth_json']) if row['request_auth_json'] else None
            runtime_files = self._load_runtime_inputs(run_id)
            self._run_in_worker(workflow, run_id, input_data, runtime_files, request_auth)
        except Exception:
            logger.exception('后台工作流执行失败: %s', run_id)
            self._fail_queued_run(run_id, worker_id, '后台工作流输入不可用')
        finally:
            self._remove_runtime_inputs(run_id)

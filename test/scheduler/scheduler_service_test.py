"""定时调度服务：调度计算、配置校验、执行器与运行记录写回。"""

from test.storage.statements import record_statement
import json
import unittest
from contextlib import contextmanager
from datetime import datetime
from unittest.mock import patch

import httpx

from models.scheduler.service import RUN_TABLE, TASK_TABLE, SchedulerError, SchedulerService


class RecordingMySQL:
    """记录 SQL 的假 MySQL：只返回调度服务需要的那几类查询结果。"""

    def __init__(self, task_row=None, current_time=None):
        self.last_error = None
        self.queries = []
        self.updates = []
        self.inserts = []
        self.schemas = []
        self.task_row = task_row
        self.current_time = current_time or datetime(2026, 9, 15, 10, 0, 0)
        self._local = type("SessionState", (), {"session": self})()

    @contextmanager
    def transaction(self):
        yield

    def execute_query(self, sql, params=None):
        sql, params = record_statement(sql, params)
        self.queries.append((sql, params))
        if "CURRENT_TIMESTAMP AS current_time_value" in sql:
            return [{"current_time_value": self.current_time}]
        if sql.startswith(f"SELECT * FROM {TASK_TABLE}"):
            return [dict(self.task_row)] if self.task_row else []
        return []

    def execute_update(self, sql, params=None):
        sql, params = record_statement(sql, params)
        self.updates.append((sql, params))
        self.last_error = None
        return 1

    def execute_insert(self, sql, params=None):
        sql, params = record_statement(sql, params)
        self.inserts.append((sql, params))
        self.last_error = None
        return 7

    def ensure_table_exists(self, *schemas):
        from sqlalchemy.schema import CreateTable
        from sqlalchemy.dialects.mysql import dialect
        self.schemas.extend(str(CreateTable(model.__table__).compile(dialect=dialect())) for model in schemas)
        return True


class FakeOracle(RecordingMySQL):
    pass


class FakeWorkflowService:
    def __init__(self, status="succeeded", workflow=None, error=None, output=None):
        self.status = status
        self.workflow = workflow if workflow is not None else {"id": 3, "name": "每日同步"}
        self.error = error
        self.output = output if output is not None else {"value": "ok"}
        self.created = []

    def get_workflow(self, workflow_id):
        return self.workflow

    def create_run(self, workflow, input_data, username, uploads=None):
        self.created.append((workflow["id"], input_data, username))
        return "run-abc"

    def get_run(self, run_id):
        return {"run_id": run_id, "status": self.status, "error": self.error, "output": self.output}


def task_row(**overrides):
    row = {
        "id": 1,
        "task_name": "每日同步",
        "task_type": "sql",
        "config_json": json.dumps({"target_db": "mysql", "mode": "update", "sql_text": "CALL sp_sync()"}, ensure_ascii=False),
        "schedule_type": "interval",
        "schedule_json": json.dumps({"interval_value": 30, "interval_unit": "minute"}),
        "timeout_seconds": 300,
        "retry_times": 0,
        "retry_interval_seconds": 0,
        "enabled": 1,
        "last_run_status": "running",
    }
    row.update(overrides)
    return row


def test_schedule_types_are_validated_and_normalized():
    assert SchedulerService.normalize_schedule("daily", {"time": "2:5"}) == {"time": "02:05"}
    assert SchedulerService.normalize_schedule("weekly", {"weekday": "3", "time": "09:30"}) == {"weekday": 3, "time": "09:30"}
    assert SchedulerService.normalize_schedule("monthly", {"month_day": 31, "time": "23:59"}) == {"month_day": 31, "time": "23:59"}
    assert SchedulerService.normalize_schedule("interval", {"interval_value": 5, "interval_unit": "minute"}) == {
        "interval_value": 5, "interval_unit": "minute",
    }
    assert SchedulerService.normalize_schedule("cron", {"cron": "0  2 * * *"}) == {"cron": "0 2 * * *"}

    invalid = (
        ("interval", {"interval_value": 5, "interval_unit": "second"}),
        ("interval", {"interval_value": 0, "interval_unit": "minute"}),
        ("interval", {"interval_value": 31, "interval_unit": "day"}),
        ("interval", {"interval_value": 5, "interval_unit": "hour,minute"}),
        ("daily", {"time": "24:00"}),
        ("daily", {"time": "abc"}),
        ("weekly", {"weekday": 8, "time": "09:00"}),
        ("monthly", {"month_day": 0, "time": "09:00"}),
        ("cron", {"cron": "0 2 * *"}),
        ("cron", {"cron": "60 2 * * *"}),
        ("cron", {"cron": "0 2 32 * *"}),
        ("cron", {"cron": "0 2 * * abc"}),
        ("hourly", {"time": "09:00"}),
    )
    for schedule_type, schedule in invalid:
        try:
            SchedulerService.normalize_schedule(schedule_type, schedule)
        except SchedulerError:
            continue
        raise AssertionError(f"无效调度被接受: {schedule_type} {schedule}")


def test_next_run_time_covers_every_schedule_type():
    interval = {"interval_value": 30, "interval_unit": "minute"}
    assert SchedulerService.next_run_time("interval", interval, datetime(2026, 9, 15, 10, 0)) == datetime(2026, 9, 15, 10, 30)

    daily = {"time": "02:30"}
    assert SchedulerService.next_run_time("daily", daily, datetime(2026, 9, 15, 1, 0)) == datetime(2026, 9, 15, 2, 30)
    assert SchedulerService.next_run_time("daily", daily, datetime(2026, 9, 15, 3, 0)) == datetime(2026, 9, 16, 2, 30)

    weekly = {"weekday": 1, "time": "09:00"}
    assert SchedulerService.next_run_time("weekly", weekly, datetime(2026, 9, 15, 10, 0)) == datetime(2026, 9, 21, 9, 0)
    assert SchedulerService.next_run_time("weekly", weekly, datetime(2026, 9, 14, 8, 0)) == datetime(2026, 9, 14, 9, 0)

    monthly = {"month_day": 31, "time": "03:00"}
    assert SchedulerService.next_run_time("monthly", monthly, datetime(2026, 9, 15, 10, 0)) == datetime(2026, 10, 31, 3, 0)
    assert SchedulerService.next_run_time("monthly", monthly, datetime(2026, 1, 31, 4, 0)) == datetime(2026, 3, 31, 3, 0)

    assert SchedulerService.next_run_time("cron", {"cron": "*/15 * * * *"}, datetime(2026, 9, 15, 10, 7)) == datetime(2026, 9, 15, 10, 15)
    assert SchedulerService.next_run_time("cron", {"cron": "0 9 * * 1-5"}, datetime(2026, 9, 18, 10, 0)) == datetime(2026, 9, 21, 9, 0)
    assert SchedulerService.next_run_time("cron", {"cron": "0 0 1 1 *"}, datetime(2026, 9, 15, 10, 0)) == datetime(2027, 1, 1, 0, 0)

    monthly_february = {"month_day": 30, "time": "00:00"}
    assert SchedulerService.next_run_time("monthly", monthly_february, datetime(2026, 2, 1, 0, 0)) == datetime(2026, 3, 30, 0, 0)


def test_schedule_text_is_readable():
    assert SchedulerService.describe_schedule("interval", {"interval_value": 30, "interval_unit": "minute"}) == "每 30 分钟"
    assert SchedulerService.describe_schedule("interval", {"interval_value": 2, "interval_unit": "hour"}) == "每 2 小时"
    assert SchedulerService.describe_schedule("daily", {"time": "02:00"}) == "每天 02:00"
    assert SchedulerService.describe_schedule("weekly", {"weekday": 7, "time": "09:00"}) == "每周日 09:00"
    assert SchedulerService.describe_schedule("monthly", {"month_day": 1, "time": "03:00"}) == "每月 1 日 03:00"
    assert SchedulerService.describe_schedule("cron", {"cron": "0 2 * * *"}) == "Cron 0 2 * * *"


def test_task_input_is_validated_per_type():
    sql = SchedulerService.normalize_task_input(
        "每日同步", "sql", {"target_db": "mysql", "mode": "auto", "sql_text": "SELECT 1"},
        "daily", {"time": "02:00"},
    )
    assert sql["config"] == {"target_db": "mysql", "mode": "auto", "sql_text": "SELECT 1"}
    assert sql["schedule"] == {"time": "02:00"}
    assert sql["timeout_seconds"] == 300 and sql["enabled"] is True

    workflow = SchedulerService.normalize_task_input(
        "跑流程", "workflow", {"workflow_id": "5", "input": '{"question": "你好"}'},
        "interval", {"interval_value": 10, "interval_unit": "minute"},
        timeout_seconds="60", retry_times="2", retry_interval_seconds="5", enabled="false",
    )
    assert workflow["config"] == {"workflow_id": 5, "input": {"question": "你好"}}
    assert workflow["timeout_seconds"] == 60 and workflow["retry_times"] == 2
    assert workflow["retry_interval_seconds"] == 5 and workflow["enabled"] is False

    http = SchedulerService.normalize_task_input(
        "调接口", "http", {"url": "http://127.0.0.1:8080/hook", "method": "post", "headers": '{"X-Token": "t"}', "body": "{}"},
        "cron", {"cron": "0 8 * * *"},
    )
    assert http["config"]["method"] == "POST"
    assert http["config"]["headers"] == {"X-Token": "t"}

    python = SchedulerService.normalize_task_input(
        "运行独立脚本", "python", {"python_code": "print('ok')"},
        "interval", {"interval_value": 10, "interval_unit": "minute"},
    )
    assert python["config"] == {"python_code": "print('ok')"}

    invalid = (
        ("", "sql", {"sql_text": "SELECT 1"}),
        ("名称", "sql", {"sql_text": "   "}),
        ("名称", "sql", {"target_db": "postgres", "sql_text": "SELECT 1"}),
        ("名称", "sql", {"mode": "exec", "sql_text": "SELECT 1"}),
        ("名称", "workflow", {"workflow_id": 0, "input": "{}"}),
        ("名称", "workflow", {"workflow_id": 1, "input": "{bad json"}),
        ("名称", "http", {"url": "ftp://host/path"}),
        ("名称", "http", {"url": "http://host/path", "method": "TRACE"}),
        ("名称", "http", {"url": "http://host/path", "headers": "[1,2]"}),
        ("名称", "python", {}),
        ("名称", "shell", {}),
    )
    for name, task_type, config in invalid:
        try:
            SchedulerService.normalize_task_input(name, task_type, config, "daily", {"time": "02:00"})
        except SchedulerError:
            continue
        raise AssertionError(f"无效任务配置被接受: {task_type} {config}")

    for overrides in ({"timeout_seconds": 4}, {"retry_times": 6}, {"retry_interval_seconds": 601}):
        try:
            SchedulerService.normalize_task_input(
                "名称", "sql", {"sql_text": "SELECT 1"}, "daily", {"time": "02:00"}, **overrides
            )
        except SchedulerError:
            continue
        raise AssertionError(f"越界的高级设置被接受: {overrides}")

    try:
        SchedulerService.normalize_task_input(
            "名称", "python", {"python_code": "x" * 50001}, "daily", {"time": "02:00"}
        )
    except SchedulerError:
        pass
    else:
        raise AssertionError("超长 Python 代码被接受")


def test_serialized_task_exposes_schedule_and_config_text():
    task = SchedulerService._serialize_task(task_row())
    assert task["schedule_text"] == "每 30 分钟"
    assert task["config_text"] == "MySQL · CALL sp_sync()"
    assert task["enabled"] is True
    assert task["config"]["sql_text"] == "CALL sp_sync()"


def test_init_tables_creates_both_tables():
    mysql = RecordingMySQL()
    SchedulerService(mysql, orm_client=mysql).init_tables()
    assert any(TASK_TABLE in schema for schema in mysql.schemas)
    assert any(RUN_TABLE in schema for schema in mysql.schemas)


def test_preview_schedule_returns_next_times():
    mysql = RecordingMySQL()
    service = SchedulerService(mysql, orm_client=mysql)
    times = service.preview_schedule("daily", {"time": "02:00"}, 3)
    assert times == ["2026-09-16 02:00:00", "2026-09-17 02:00:00", "2026-09-18 02:00:00"]


def test_claim_task_builds_due_conditions():
    mysql = RecordingMySQL()
    service = SchedulerService(mysql, orm_client=mysql)

    assert service._claim_task(9, require_due=True) is True
    sql, params = mysql.updates[0]
    assert sql.startswith(f"UPDATE {TASK_TABLE} SET last_run_status = 'running'")
    assert "enabled = 1" in sql
    assert "next_run_at <= CURRENT_TIMESTAMP" in sql
    assert "last_run_status <> 'running'" in sql
    assert params == (9,)

    assert service._claim_task(9, require_due=False) is True
    manual_sql = mysql.updates[1][0]
    assert "enabled = 1" not in manual_sql
    assert "next_run_at" not in manual_sql


def test_execute_sql_dispatches_by_mode():
    class MySQL(RecordingMySQL):
        def execute_query(self, sql, params=None):
            sql, params = record_statement(sql, params)
            self.queries.append((sql, params))
            return [{"id": 1, "created_at": datetime(2026, 9, 15, 1, 2, 3)}]

        def execute_update(self, sql, params=None):
            sql, params = record_statement(sql, params)
            self.updates.append((sql, params))
            return 3

    mysql = MySQL()
    service = SchedulerService(mysql, orm_client=mysql)

    message, detail = service._execute_sql({"config": {"target_db": "mysql", "mode": "auto", "sql_text": "SELECT id FROM t"}})
    assert message == "查询返回 1 行"
    assert detail["preview"] == [{"id": 1, "created_at": "2026-09-15 01:02:03"}]

    message, detail = service._execute_sql({"config": {"target_db": "mysql", "mode": "auto", "sql_text": "CALL sp_sync()"}})
    assert message == "执行完成，影响 3 行" and detail["affected_rows"] == 3

    message, _ = service._execute_sql({"config": {"target_db": "mysql", "mode": "query", "sql_text": "DELETE FROM t"}})
    assert message == "查询返回 1 行"

    class BrokenMySQL(MySQL):
        def execute_query(self, sql, params=None):
            sql, params = record_statement(sql, params)
            self.last_error = RuntimeError("syntax error")
            return None

        def execute_update(self, sql, params=None):
            sql, params = record_statement(sql, params)
            self.last_error = RuntimeError("syntax error")
            return 0

    broken = SchedulerService(BrokenMySQL(), orm_client=BrokenMySQL())
    for mode in ("query", "update"):
        try:
            broken._execute_sql({"config": {"target_db": "mysql", "mode": mode, "sql_text": "SELECT 1"}})
        except SchedulerError as exc:
            assert "syntax error" in str(exc)
            continue
        raise AssertionError(f"{mode} 模式的 SQL 失败没有被抛出")

    class Oracle(RecordingMySQL):
        def execute_query(self, sql, params=None):
            sql, params = record_statement(sql, params)
            self.queries.append((sql, params))
            return []

    oracle = Oracle()
    SchedulerService(RecordingMySQL(), oracle, orm_client=RecordingMySQL())._execute_sql(
        {"config": {"target_db": "oracle", "mode": "update", "sql_text": "BEGIN p(); END;"}}
    )
    assert oracle.updates[0][0] == "BEGIN p(); END;"


def test_execute_python_uses_clean_environment_and_reports_output():
    service = SchedulerService(RecordingMySQL(), FakeOracle(), orm_client=RecordingMySQL())
    message, detail = service._execute_python({
        "timeout_seconds": 10,
        "config": {"python_code": "import os\nprint(','.join(sorted(os.environ)))"},
    })
    assert message == "Python 脚本执行成功，退出码 0"
    assert detail["exit_code"] == 0
    environment = set(detail["stdout"].strip().split(","))
    assert {"LANG", "LC_ALL", "PATH"} <= environment
    assert not {"HOME", "PYTHONPATH", "DATABASE_URL"} & environment

    try:
        service._execute_python({
            "timeout_seconds": 10,
            "config": {"python_code": "raise SystemExit(3)"},
        })
    except SchedulerError as exc:
        assert "退出码 3" in str(exc)
    else:
        raise AssertionError("Python 非零退出没有被识别为失败")


def test_execute_workflow_waits_for_terminal_status():
    service = SchedulerService(RecordingMySQL(), FakeOracle(), FakeWorkflowService(), orm_client=RecordingMySQL())
    message, detail = service._execute_workflow({"config": {"workflow_id": 3, "input": {"question": "你好"}}, "timeout_seconds": 30})
    assert "工作流执行成功" in message
    assert detail["run_id"] == "run-abc"
    assert service.workflow_service.created == [(3, {"question": "你好"}, "scheduler")]

    failed = SchedulerService(RecordingMySQL(), FakeOracle(), FakeWorkflowService("failed", error="节点报错"), orm_client=RecordingMySQL())
    try:
        failed._execute_workflow({"config": {"workflow_id": 3, "input": {}}, "timeout_seconds": 30})
    except SchedulerError as exc:
        assert "节点报错" in str(exc)
    else:
        raise AssertionError("工作流失败没有被抛出")

    missing = SchedulerService(RecordingMySQL(), FakeOracle(), FakeWorkflowService(workflow=None), orm_client=RecordingMySQL())
    missing.workflow_service.workflow = None
    try:
        missing._execute_workflow({"config": {"workflow_id": 99, "input": {}}, "timeout_seconds": 30})
    except SchedulerError as exc:
        assert "工作流不存在" in str(exc)
    else:
        raise AssertionError("工作流不存在没有被抛出")

    timeout = SchedulerService(RecordingMySQL(), FakeOracle(), FakeWorkflowService("running"), orm_client=RecordingMySQL())
    try:
        timeout._execute_workflow({"config": {"workflow_id": 3, "input": {}}, "timeout_seconds": 0})
    except SchedulerError as exc:
        assert "超时" in str(exc)
    else:
        raise AssertionError("工作流等待超时没有被抛出")


def test_execute_http_sends_body_and_reports_status():
    received = []

    def respond(request):
        received.append((request.method, request.url.path, request.headers.get('Content-Type'), request.content))
        if request.url.path == '/network-error':
            raise httpx.ConnectError('connection refused', request=request)
        return httpx.Response(500 if request.url.path == '/fail' else 200, text='fixture')

    with httpx.Client(transport=httpx.MockTransport(respond)) as client, \
            patch('models.scheduler.execution.httpx.request', side_effect=client.request) as request:
        service = SchedulerService(RecordingMySQL(), FakeOracle(), orm_client=RecordingMySQL())

        def execute(path, method='GET', body='', headers=None):
            return service._execute_http({
                'timeout_seconds': 10,
                'config': {'url': 'http://scheduler-fixture.invalid' + path, 'method': method,
                           'headers': headers or {}, 'body': body},
            })

        message, detail = execute('/ok', 'POST', '{"ds":"2026-09-15"}')
        assert detail['status_code'] == 200
        assert '200' in message
        assert received[-1] == ('POST', '/ok', 'application/json', b'{"ds":"2026-09-15"}')
        assert request.call_args.kwargs['timeout'] == 10
        assert request.call_args.kwargs['follow_redirects'] is True
        execute('/plain', 'GET', 'hello', {'X-Token': 't'})
        assert received[-1] == ('GET', '/plain', 'text/plain; charset=utf-8', b'hello')
        with unittest.TestCase().assertRaisesRegex(SchedulerError, '接口返回 500'):
            execute('/fail')
        with unittest.TestCase().assertRaisesRegex(SchedulerError, '接口调用失败'):
            execute('/network-error')


def test_execute_run_writes_history_and_reschedules():
    mysql = RecordingMySQL(task_row())
    service = SchedulerService(mysql, FakeOracle(), orm_client=mysql)
    service._execute = lambda task: ("执行完成，影响 2 行", {"mode": "update", "affected_rows": 2})

    result = service.execute_run(1, 7, "schedule")
    assert result["success"] is True and result["attempts"] == 1

    run_sql, run_params = mysql.updates[0]
    assert f"UPDATE {RUN_TABLE}" in run_sql
    assert run_params[:2] == ("success", datetime(2026, 9, 15, 10, 0, 0))
    assert run_params[2] == datetime(2026, 9, 15, 10, 0, 0)
    assert run_params[-1] == 7
    assert json.loads(run_params[5])["attempts"] == 1

    task_sql, task_params = mysql.updates[1]
    assert f"UPDATE {TASK_TABLE} SET" in task_sql
    assert "next_run_at = CASE WHEN enabled = 1 THEN %s END" in task_sql
    assert "run_count = (run_count + 1)" in task_sql
    assert task_params[-2] == datetime(2026, 9, 15, 10, 30)  # 间隔 30 分钟
    assert task_params[-1] == 1

    mysql.updates.clear()
    service.execute_run(1, 8, "manual")
    manual_sql = mysql.updates[1][0]
    assert "next_run_at" not in manual_sql
    assert mysql.updates[1][1][-1] == 1


def test_execute_run_retries_then_reports_failure():
    attempts = {"count": 0}

    def flaky(task):
        attempts["count"] += 1
        if attempts["count"] < 3:
            raise SchedulerError("临时失败")
        return "重试后成功", {"mode": "update"}

    mysql = RecordingMySQL(task_row(retry_times=2))
    service = SchedulerService(mysql, FakeOracle(), orm_client=mysql)
    service._execute = flaky
    result = service.execute_run(1, 7, "schedule")
    assert result["success"] is True and result["attempts"] == 3
    assert "第 3 次尝试成功" in result["message"]

    def always_fail(task):
        raise SchedulerError("SQL 执行失败：表不存在")

    mysql = RecordingMySQL(task_row(retry_times=1))
    service = SchedulerService(mysql, FakeOracle(), orm_client=mysql)
    service._execute = always_fail
    result = service.execute_run(1, 8, "schedule")
    assert result["success"] is False
    assert result["message"] == "执行失败：SQL 执行失败：表不存在（已重试 1 次）"
    assert mysql.updates[0][1][0] == "failed"
    assert json.loads(mysql.updates[0][1][5])["error"] == "SQL 执行失败：表不存在"
    assert mysql.updates[1][1][4] == 1  # fail_count + 1


def test_execute_run_keeps_schedule_for_disabled_task():
    mysql = RecordingMySQL(task_row(enabled=0))
    service = SchedulerService(mysql, FakeOracle(), orm_client=mysql)
    service._execute = lambda task: ("执行完成", {"mode": "update"})
    service.execute_run(1, 7, "schedule")
    assert mysql.updates[1][1][-2] is None


def test_summary_and_prune_queries():
    from test.storage.orm_support import MemoryDatabase
    from models.scheduler.entities import SchedulerTask, SchedulerRun
    from sqlalchemy import insert, select, func
    from datetime import timedelta
    database = MemoryDatabase()
    try:
        service = SchedulerService(RecordingMySQL(), orm_client=database)
        task_id = database.execute_insert(insert(SchedulerTask.__table__).values(task_name='task', task_type='sql', config_json='{}', schedule_type='daily', schedule_json='{}', created_by='alice'))
        for status in ('success', 'failed', 'running'):
            database.execute_update(insert(SchedulerRun.__table__).values(task_id=task_id, task_name='task', task_type='sql', status=status, started_at=datetime.now()))
        database.execute_update(insert(SchedulerRun.__table__).values(task_id=task_id, task_name='task', task_type='sql', started_at=datetime.now() - timedelta(days=10000)))
        assert service.summary('alice') == {'today_total': 3, 'today_success': 1, 'today_failed': 1, 'today_running': 1}
        assert service.summary('bob')['today_total'] == 0
        assert service.prune_runs() == 1
        assert database.execute_query(select(func.count().label('total')).select_from(SchedulerRun))[0]['total'] == 3
    finally:
        database.storage.engine.dispose()


class SchedulerServiceTest(unittest.TestCase):
    """把上面的函数式用例交给 unittest discover 收集。"""

    test_schedule_types_are_validated_and_normalized = staticmethod(test_schedule_types_are_validated_and_normalized)
    test_next_run_time_covers_every_schedule_type = staticmethod(test_next_run_time_covers_every_schedule_type)
    test_schedule_text_is_readable = staticmethod(test_schedule_text_is_readable)
    test_task_input_is_validated_per_type = staticmethod(test_task_input_is_validated_per_type)
    test_serialized_task_exposes_schedule_and_config_text = staticmethod(test_serialized_task_exposes_schedule_and_config_text)
    test_init_tables_creates_both_tables = staticmethod(test_init_tables_creates_both_tables)
    test_preview_schedule_returns_next_times = staticmethod(test_preview_schedule_returns_next_times)
    test_claim_task_builds_due_conditions = staticmethod(test_claim_task_builds_due_conditions)
    test_execute_sql_dispatches_by_mode = staticmethod(test_execute_sql_dispatches_by_mode)
    test_execute_python_uses_clean_environment_and_reports_output = staticmethod(test_execute_python_uses_clean_environment_and_reports_output)
    test_execute_workflow_waits_for_terminal_status = staticmethod(test_execute_workflow_waits_for_terminal_status)
    test_execute_http_sends_body_and_reports_status = staticmethod(test_execute_http_sends_body_and_reports_status)
    test_execute_run_writes_history_and_reschedules = staticmethod(test_execute_run_writes_history_and_reschedules)
    test_execute_run_retries_then_reports_failure = staticmethod(test_execute_run_retries_then_reports_failure)
    test_execute_run_keeps_schedule_for_disabled_task = staticmethod(test_execute_run_keeps_schedule_for_disabled_task)
    test_summary_and_prune_queries = staticmethod(test_summary_and_prune_queries)


if __name__ == "__main__":
    unittest.main()

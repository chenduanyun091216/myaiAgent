from test.storage.statements import record_statement
import os
import sys
from datetime import datetime
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from models.data_integration.service import DataIntegrationError, DataIntegrationService


class FakeClient:
    def __init__(self, database, rows):
        self.database = database
        self.rows = rows
        self.last_error = None
        self.queries = []
        self.updates = []
        self.inserts = []

    def execute_query(self, sql, params=None):
        sql, params = record_statement(sql, params)
        self.last_error = None
        self.queries.append((sql, params))
        if self.database == "mysql" and sql.startswith("SHOW COLUMNS"):
            return [
                {"Field": "id", "Key": "PRI"},
                {"Field": "name", "Key": ""},
            ]
        if sql.startswith("SELECT `") or sql.startswith('SELECT "'):
            return self.rows
        if "CURRENT_TIMESTAMP AS current_time_value" in sql:
            return [{"current_time_value": datetime(2026, 9, 11, 10, 0)}]
        return []

    def execute_update(self, sql, params=None):
        sql, params = record_statement(sql, params)
        self.last_error = None
        self.updates.append((sql, params))
        return 2

    def execute_many(self, sql, params):
        sql, _ = record_statement(sql)
        self.last_error = None
        self.inserts.append((sql, params))
        return len(params)


class UnavailableClient(FakeClient):
    def execute_query(self, sql, params=None):
        sql, params = record_statement(sql, params)
        if sql == "SELECT 1":
            self.last_error = ConnectionError("connection refused")
            return None
        return super().execute_query(sql, params)


class UnreadableSourceClient(FakeClient):
    def execute_query(self, sql, params=None):
        sql, params = record_statement(sql, params)
        if sql.startswith("SELECT 1 FROM `source_table`"):
            self.last_error = PermissionError("source table is not readable")
            return None
        return super().execute_query(sql, params)


class PagedSourceClient(FakeClient):
    def execute_query(self, sql, params=None):
        sql, params = record_statement(sql, params)
        if sql.startswith("SELECT `"):
            self.last_error = None
            self.queries.append((sql, params))
            if "id` > %s" in sql and params and params[-1] == 2:
                return []
            if "id` > %s" in sql:
                return [{"id": 2, "name": "乙"}]
            return [{"id": 1, "name": "甲"}]
        return super().execute_query(sql, params)


def test_normalize_rejects_unsafe_values_and_accepts_mysql():
    data = DataIntegrationService.normalize_input(
        "同步", "mysql", "source_table", "mysql", "TARGET_TABLE",
        source_where="WHERE status = 1",
    )
    assert data["source_where"] == "status = 1"
    assert data["source_db"] == "mysql"
    assert data["target_db"] == "mysql"

    for value in ("source;DROP TABLE x", "source table", "a.b.c"):
        try:
            DataIntegrationService.normalize_table(value)
        except DataIntegrationError:
            continue
        raise AssertionError(f"unsafe table accepted: {value}")

    for value in ("id = 1; DELETE FROM target", "-- id = 1", "UPDATE target SET id = 1"):
        try:
            DataIntegrationService.normalize_input("x", "mysql", "source", "mysql", "mysql", value)
        except DataIntegrationError:
            continue
        raise AssertionError(f"unsafe where accepted: {value}")




def test_integration_validation_checks_both_connections_and_common_columns():
    mysql = FakeClient("mysql", [])
    target = FakeClient("mysql", [])
    service = DataIntegrationService(mysql, orm_client=mysql, target_mysql_client=target)

    data = service.validate_integration(
        "mysql", "source_table", "mysql", "target_table"
    )

    assert data["source_db"] == "mysql"
    assert data["target_db"] == "mysql"
    assert any(sql == "SELECT 1" for sql, _ in mysql.queries)
    assert any(sql == "SELECT 1" for sql, _ in target.queries)
    assert any("SHOW COLUMNS" in sql for sql, _ in mysql.queries)
    assert any("SHOW COLUMNS" in sql for sql, _ in target.queries)


def test_integration_validation_rejects_unavailable_connection_and_same_endpoint():
    try:
        DataIntegrationService(
            UnavailableClient("mysql", []), orm_client=FakeClient("mysql", []), target_mysql_client=FakeClient("mysql", [])).validate_integration("mysql", "source_table", "mysql", "target_table")
    except RuntimeError as exc:
        assert "MySQL 连接失败" in str(exc)
    else:
        raise AssertionError("unavailable MySQL connection was accepted")

    try:
        DataIntegrationService(FakeClient("mysql", []), orm_client=FakeClient("mysql", [])).validate_integration(
            "mysql", "same_table", "mysql", "same_table"
        )
    except DataIntegrationError as exc:
        assert "同库同表" in str(exc)
    else:
        raise AssertionError("same source and target endpoint was accepted")


def test_integration_preflight_runs_before_target_delete():
    mysql = UnreadableSourceClient("mysql", [{"id": 1, "name": "甲"}])
    target = FakeClient("mysql", [])

    try:
        DataIntegrationService(mysql, orm_client=mysql, target_mysql_client=target).integrate(
            "mysql", "source_table", "mysql", "target_table",
            delete_before_write=True,
        )
    except RuntimeError as exc:
        assert "校验源表 mysql.source_table 读取失败" in str(exc)
    else:
        raise AssertionError("unreadable source table was accepted")

    assert target.updates == []
    assert target.inserts == []


def test_integrate_mysql_to_mysql_uses_mysql_upsert():
    mysql = FakeClient("mysql", [{"id": 1, "name": "甲"}])
    target = FakeClient("mysql", [])
    service = DataIntegrationService(mysql, orm_client=mysql, target_mysql_client=target)

    result = service.integrate("mysql", "SOURCE_TABLE", "mysql", "target_table")

    assert result["success"] is True
    assert result["written_rows"] == 1
    sql, params = target.inserts[0]
    assert "ON DUPLICATE KEY UPDATE" in sql
    assert params == [(1, "甲")]




def test_integration_reads_and_writes_one_batch_at_a_time():
    mysql = PagedSourceClient("mysql", [])
    target = FakeClient("mysql", [])
    service = DataIntegrationService(mysql, orm_client=mysql, target_mysql_client=target)

    with patch("models.data_integration.service.config.DATA_INTEGRATION_BATCH_SIZE", 1):
        result = service.integrate("mysql", "source_table", "mysql", "target_table")

    assert result["selected_rows"] == 2
    source_queries = [query for query, _ in mysql.queries if query.startswith("SELECT `")]
    assert len(source_queries) == 3
    assert "id` > %s" in source_queries[1]
    assert len(target.inserts) == 2


def test_integrate_can_delete_target_before_writing():
    mysql = FakeClient("mysql", [{"id": 1, "name": "甲"}])
    target = FakeClient("mysql", [])
    service = DataIntegrationService(mysql, orm_client=mysql, target_mysql_client=target)

    result = service.integrate(
        "mysql", "source_table", "mysql", "target_table",
        delete_before_write=True, delete_where="id = 1",
    )

    assert result["deleted_rows"] == 2
    assert target.updates[0][0] == 'DELETE FROM `target_table` WHERE id = 1'


def test_schedule_next_run():
    daily = DataIntegrationService.normalize_input(
        "daily", "mysql", "source", "mysql", "mysql",
        schedule_type="daily", daily_time="02:30",
    )
    assert DataIntegrationService._next_run_at(datetime(2026, 9, 11, 1, 0), daily) == datetime(2026, 9, 11, 2, 30)
    assert DataIntegrationService._next_run_at(datetime(2026, 9, 11, 3, 0), daily) == datetime(2026, 9, 12, 2, 30)

    monthly = DataIntegrationService.normalize_input(
        "monthly", "mysql", "source", "mysql", "mysql",
        schedule_type="monthly", month_day=31, daily_time="02:30",
    )
    assert monthly["month_day"] == 31
    assert DataIntegrationService._next_run_at(datetime(2026, 1, 31, 3, 0), monthly) == datetime(2026, 3, 31, 2, 30)

    for invalid_day in (0, 32, "bad"):
        try:
            DataIntegrationService.normalize_input(
                "monthly", "mysql", "source", "mysql", "mysql",
                schedule_type="monthly", month_day=invalid_day, daily_time="02:30",
            )
        except DataIntegrationError:
            continue
        raise AssertionError(f"invalid monthly day was accepted: {invalid_day}")


def test_manual_strategy_claim_blocks_manual_and_due_execution():
    from sqlalchemy import create_engine, insert, update
    from client.orm_client import ORMClient
    from models.data_integration.entities import IntegrationStrategy
    from models.storage.database import BusinessDatabase

    engine = create_engine("sqlite://")
    orm = ORMClient(BusinessDatabase(engine))
    try:
        mysql = FakeClient("mysql", [])
        target = FakeClient("mysql", [])
        manual = DataIntegrationService(mysql, orm_client=orm, target_mysql_client=target)
        scheduler = DataIntegrationService(mysql, orm_client=orm, target_mysql_client=target)
        table = IntegrationStrategy.__table__
        table.create(engine)
        strategy_id = orm.execute_insert(insert(table).values(
            strategy_name="test", source_db="mysql", source_table="source",
            target_db="mysql", target_table="mysql", created_by="test",
        ))
        assert manual._claim_manual_strategy(strategy_id)
        assert scheduler.get_strategy(strategy_id)["last_run_status"] == "running"
        assert not scheduler._claim_manual_strategy(strategy_id)
        with patch.dict(os.environ, {"MYAI_PROCESS_ROLE": "scheduler"}):
            assert not scheduler._claim_due_strategy(strategy_id)
        assert scheduler.update_strategy(strategy_id) is None
        assert scheduler.get_strategy(strategy_id)["last_run_status"] == "running"
        assert not scheduler.delete_strategy(strategy_id)
        orm.execute_update(update(table).where(table.c.id == strategy_id).values(last_run_status="success"))
        assert manual._claim_manual_strategy(strategy_id)
    finally:
        orm.storage.engine.dispose()


if __name__ == "__main__":
    test_normalize_rejects_unsafe_values_and_accepts_mysql()
    test_integration_validation_checks_both_connections_and_common_columns()
    test_integration_validation_rejects_unavailable_connection_and_same_endpoint()
    test_integration_preflight_runs_before_target_delete()
    test_integrate_mysql_to_mysql_uses_mysql_upsert()
    test_integration_reads_and_writes_one_batch_at_a_time()
    test_integrate_can_delete_target_before_writing()
    test_schedule_next_run()
    test_manual_strategy_claim_blocks_manual_and_due_execution()

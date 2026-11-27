from test.storage.statements import record_statement
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from models.manager.task_stats import DataTaskService


class FakeMySQL:
    last_error = None

    def execute_query(self, sql, params=None):
        sql, params = record_statement(sql, params)
        if "jxai_data_distribution_strategy" in sql:
            return [{"total_count": 2, "failed_count": 1}]
        if "jxai_data_integration_strategy" in sql:
            return [{"total_count": 3, "failed_count": 0}]
        if "jxai_scheduler_task" in sql:
            return [{"total_count": 4, "failed_count": 2}]
        raise AssertionError(f"unexpected SQL: {sql}")


def test_daily_summary_includes_all_data_management_task_tables():
    service = DataTaskService(FakeMySQL())
    summary = service.daily_summary()

    assert summary == {
        "failed": 3,
        "total": 9,
        "by_type": {
            "distribution": {"failed": 1, "total": 2},
            "integration": {"failed": 0, "total": 3},
            "scheduler": {"failed": 2, "total": 4},
        },
    }


def test_summary_counts_enabled_tasks_regardless_of_schedule():
    from sqlalchemy import column, create_engine, table

    tasks = table("tasks", column("enabled"), column("created_at"),
                  column("last_run_at"), column("next_run_at"), column("last_run_status"))
    engine = create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE tasks (enabled INTEGER, created_at TEXT, last_run_at TEXT, "
                "next_run_at TEXT, last_run_status TEXT)"
            )
            connection.exec_driver_sql(
                "INSERT INTO tasks VALUES "
                "(1, DATE('now', '-30 days'), DATE('now', '-12 days'), DATE('now', '+18 days'), 'success'), "
                "(1, CURRENT_DATE, CURRENT_DATE, CURRENT_DATE, 'failed'), "
                "(0, CURRENT_DATE, CURRENT_DATE, CURRENT_DATE, 'failed')"
            )
            row = connection.execute(DataTaskService._summary_statement(tasks.c)).one()
            assert (row.total_count, row.failed_count) == (2, 1)
    finally:
        engine.dispose()

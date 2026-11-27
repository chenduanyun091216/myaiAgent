import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from models.data_import.service import DataImportError, DataImportService


class FakeClient:
    def __init__(self, table_exists=True):
        self.table_exists = table_exists
        self.last_error = None
        self.updates = []
        self.batches = []

    def execute_query(self, sql, params=None):
        if sql == "SELECT 1":
            return [{"health": 1}]
        if "information_schema.tables" in sql:
            return [{"table_exists": 1}] if self.table_exists else []
        if sql.startswith("SHOW COLUMNS"):
            return [
                {"Field": "id", "Key": "PRI"},
                {"Field": "name", "Key": ""},
            ]
        return []

    def execute_update(self, sql, params=None):
        self.updates.append((sql, params))
        self.last_error = None
        return 0

    def execute_many(self, sql, params):
        self.batches.append((sql, list(params)))
        self.last_error = None
        return len(params)


class FakeOracleClient(FakeClient):
    def health_check(self):
        return True

    def execute_query(self, sql, params=None):
        if "USER_TABLES" in sql:
            return [{"TABLE_NAME": "PEOPLE"}]
        if "USER_TAB_COLUMNS" in sql:
            return [
                {"COLUMN_NAME": "ID", "DATA_TYPE": "VARCHAR2", "DATA_SCALE": None},
                {"COLUMN_NAME": "NAME", "DATA_TYPE": "VARCHAR2", "DATA_SCALE": None},
            ]
        if "USER_CONS_COLUMNS" in sql:
            return []
        return super().execute_query(sql, params)


def test_preview_returns_top_ten_and_same_name_mapping():
    client = FakeClient()
    service = DataImportService(mysql_client=client, oracle_client=client)
    content = "id,name\n" + "\n".join(f"{index},name-{index}" for index in range(12))

    result = service.preview_file(io.BytesIO(content.encode()), "people.csv", "mysql", "people")

    assert result["target_exists"] is True
    assert result["total_rows"] == 12
    assert len(result["preview"]) == 10
    assert result["mappings"] == [
        {"source": "id", "target": "id"},
        {"source": "name", "target": "name"},
    ]
    assert result["missing_primary_keys"] == []


def test_import_writes_batches_and_reports_counts():
    client = FakeClient()
    service = DataImportService(mysql_client=client, oracle_client=client)
    content = "id,name\n1,甲\n2,乙\n"

    events = list(service.import_file(io.BytesIO(content.encode()), "people.csv", "mysql", "people"))

    assert events[-1]["type"] == "complete"
    assert events[-1]["success"] is True
    assert events[-1]["processed"] == 2
    assert events[-1]["success_count"] == 2
    assert len(client.batches) == 1
    assert "ON DUPLICATE KEY UPDATE" in client.batches[0][0]


def test_missing_table_requires_explicit_create_confirmation():
    client = FakeClient(table_exists=False)
    service = DataImportService(mysql_client=client, oracle_client=client)
    content = "id,name\n1,甲\n"

    try:
        list(service.import_file(io.BytesIO(content.encode()), "people.csv", "mysql", "people"))
    except DataImportError as exc:
        assert "勾选" in str(exc)
    else:
        raise AssertionError("missing target table was imported without confirmation")

    events = list(service.import_file(
        io.BytesIO(content.encode()), "people.csv", "mysql", "people", create_table=True
    ))
    assert events[-1]["success"] is True
    assert client.updates and client.updates[0][0].startswith("CREATE TABLE")


def test_oracle_varchar_receives_string_values():
    client = FakeOracleClient()
    service = DataImportService(mysql_client=client, oracle_client=client)
    content = "id,name\n1,甲\n2,乙\n"

    events = list(service.import_file(io.BytesIO(content.encode()), "people.csv", "oracle", "people"))

    assert events[-1]["success"] is True
    assert client.batches[0][1][0] == ("1", "甲")


if __name__ == "__main__":
    test_preview_returns_top_ten_and_same_name_mapping()
    test_import_writes_batches_and_reports_counts()
    test_missing_table_requires_explicit_create_confirmation()
    test_oracle_varchar_receives_string_values()

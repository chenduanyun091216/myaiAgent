import asyncio

import views.redis_view as redis_view
from models.exceptions import InvalidRequestException
from models.vector.service import VectorService
from models.vector.entities import VectorDocument
from models.vector.knowledge import KnowledgeRepository
from test.storage.orm_support import MemoryDatabase


class FakeRequest:
    def __init__(self, data):
        self._data = data

    async def json(self):
        return self._data


class FakeRedis:
    def __init__(self):
        self.store = {}

    def get(self, key):
        return self.store[key][1] if key in self.store else None

    def setex(self, key, ttl, value):
        assert ttl == 600
        return self.set(key, value)

    def set(self, key, value):
        self.store[key] = ("string", value)
        return True


class FakeMysql:
    def __init__(self, rows=None):
        self.rows = rows if rows is not None else []
        self.executed_sql = None
        self.executed_params = None

    def execute_query(self, sql, params=None):
        self.executed_sql = sql
        self.executed_params = params
        return self.rows

    def ensure_table_exists(self, table_schema):
        return True


SAMPLE_ROWS = [
    {"id": "1", "collection_name": "110017_columns", "document": "不满意工单数|double|bmygds|"},
    {"id": "2", "collection_name": "110017_columns", "document": "变压器类型|string|byqlx|柱上变压器,配电变压器"},
    {"id": "3", "collection_name": "110017_columns", "document": "变压器型号|string|byqxh|"},
]

EXPECTED_TEXT = (
    "格式为`指标名称|指标类型|指标字段|指标枚举值`，值如下：\n"
    "不满意工单数|double|bmygds|\n"
    "变压器类型|string|byqlx|柱上变压器,配电变压器\n"
    "变压器型号|string|byqxh|"
)


def prepared_service(rows=None, redis=None):
    orm = MemoryDatabase()
    with orm.storage.transaction() as session:
        for row in rows or []:
            session.add(VectorDocument(**row))
    return VectorService(mysql_client=FakeMysql(), redis_client=redis or FakeRedis(), orm_client=orm)


def test_prepare_string_to_redis_writes_expected_text():
    fake_redis = FakeRedis()
    fake_mysql = FakeMysql(SAMPLE_ROWS)
    service = prepared_service(fake_mysql.rows, fake_redis)

    result = service.prepare_string_to_redis({
        "source_table": "jxai_vector_documents",
        "collection_name": "110017_columns",
        "document_format": "指标名称|指标类型|指标字段|指标枚举值",
        "document_fields": "document",
    })

    assert result["key"] == "110017_columns"
    assert result["rows"] == 3
    assert result["text"] == EXPECTED_TEXT
    assert result["bytes"] == len(EXPECTED_TEXT.encode("utf-8"))
    assert KnowledgeRepository(service.orm.storage, fake_redis).read("110017_columns") == EXPECTED_TEXT
    assert fake_redis.get("110017_columns") is None
    assert result["storage"] == "mysql"
    fake_redis.store.clear()
    assert KnowledgeRepository(service.orm.storage, fake_redis).read("110017_columns") == EXPECTED_TEXT


def test_prepare_string_endpoint_returns_success():
    fake_redis = FakeRedis()
    fake_mysql = FakeMysql(SAMPLE_ROWS)
    original = redis_view.VectorService
    service = prepared_service(fake_mysql.rows, fake_redis)
    redis_view.VectorService = lambda: service
    try:
        response = asyncio.run(redis_view.prepare_string(FakeRequest({
        "source_table": "jxai_vector_documents",
            "collection_name": "110017_columns",
            "document_format": "指标名称|指标类型|指标字段|指标枚举值",
            "document_fields": "document",
        })))
    finally:
        redis_view.VectorService = original

    assert response["success"] is True
    assert response["key"] == "110017_columns"
    assert response["rows"] == 3
    assert response["text"] == EXPECTED_TEXT
    assert KnowledgeRepository(service.orm.storage, fake_redis).read("110017_columns") == EXPECTED_TEXT
    assert fake_redis.get("110017_columns") is None


def test_prepare_string_defaults_source_table_to_jxai_vector_documents():
    fake_redis = FakeRedis()
    fake_mysql = FakeMysql(SAMPLE_ROWS)
    service = prepared_service(fake_mysql.rows, fake_redis)

    service.prepare_string_to_redis({
        "collection_name": "110017_columns",
        "document_format": "指标名称|指标类型|指标字段|指标枚举值",
        "document_fields": "document",
    })

    assert KnowledgeRepository(service.orm.storage, fake_redis).read("110017_columns") == EXPECTED_TEXT


def test_prepare_string_supports_document_fields_list():
    fake_redis = FakeRedis()
    fake_mysql = FakeMysql([
        {"id": "1", "collection_name": "110017_columns", "document": "不满意工单数|double|bmygds|"},
        {"id": "2", "collection_name": "110017_columns", "document": "变压器类型|string|byqlx|柱上变压器,配电变压器"},
    ])
    service = prepared_service(fake_mysql.rows, fake_redis)

    result = service.prepare_string_to_redis({
        "collection_name": "110017_columns",
        "document_format": "指标名称|指标类型|指标字段|指标枚举值",
        "document_fields": ["document"],
    })

    assert result["rows"] == 2
    assert "变压器类型|string|byqlx|柱上变压器,配电变压器" in result["text"]


def test_prepare_string_requires_collection_name():
    service = prepared_service()
    try:
        service.prepare_string_to_redis({
        "source_table": "jxai_vector_documents",
            "document_format": "指标名称|指标类型|指标字段|指标枚举值",
            "document_fields": "document",
        })
        assert False, "应当抛出 InvalidRequestException"
    except InvalidRequestException as exc:
        assert "collection_name" in str(exc)


def test_prepare_string_rejects_invalid_collection_name():
    service = prepared_service()
    try:
        service.prepare_string_to_redis({
            "collection_name": "bad name; drop",
            "document_format": "指标名称|指标类型|指标字段|指标枚举值",
            "document_fields": "document",
        })
        assert False, "应当抛出 InvalidRequestException"
    except InvalidRequestException as exc:
        assert "collection_name" in str(exc)


def test_prepare_string_requires_document_format():
    service = prepared_service()
    try:
        service.prepare_string_to_redis({
            "collection_name": "110017_columns",
            "document_fields": "document",
        })
        assert False, "应当抛出 InvalidRequestException"
    except InvalidRequestException as exc:
        assert "document_format" in str(exc)


def test_prepare_string_requires_document_fields():
    service = prepared_service()
    try:
        service.prepare_string_to_redis({
            "collection_name": "110017_columns",
            "document_format": "指标名称|指标类型|指标字段|指标枚举值",
        })
        assert False, "应当抛出 InvalidRequestException"
    except InvalidRequestException as exc:
        assert "document_fields" in str(exc)


def test_prepare_string_rejects_missing_source_fields():
    fake_redis = FakeRedis()
    fake_mysql = FakeMysql([
        {"id": "1", "collection_name": "110017_columns", "document": "a|b|c|"},
    ])
    service = prepared_service(fake_mysql.rows, fake_redis)
    try:
        service.prepare_string_to_redis({
            "collection_name": "110017_columns",
            "document_format": "指标名称|指标类型|指标字段|指标枚举值",
            "document_fields": "not_exist_field",
        })
        assert False, "应当抛出 InvalidRequestException"
    except InvalidRequestException as exc:
        assert "not_exist_field" in str(exc)


if __name__ == "__main__":
    test_prepare_string_to_redis_writes_expected_text()
    test_prepare_string_endpoint_returns_success()
    test_prepare_string_defaults_source_table_to_jxai_vector_documents()
    test_prepare_string_supports_document_fields_list()
    test_prepare_string_requires_collection_name()
    test_prepare_string_rejects_invalid_collection_name()
    test_prepare_string_requires_document_format()
    test_prepare_string_requires_document_fields()
    test_prepare_string_rejects_missing_source_fields()
    print("全部测试通过")

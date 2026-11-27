from functools import wraps
from unittest.mock import AsyncMock, Mock, patch

from test.storage.support import isolated_storage, isolated_storage_test
import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from fastapi import FastAPI
from fastapi.testclient import TestClient

from views import chromadb_view
from models.vector import import_runtime
from models.manager.entities import CollectionOwner, User


class FakeRequest:
    def __init__(self, data):
        self.data = data

    async def json(self):
        return self.data


class FakeChroma:
    def query_documents(self, _query_texts, _n_results):
        return {
            "documents": [["低相关", "高相关"]],
            "distances": [[0.1, 0.2]],
            "metadatas": [[{"id": 1}, {"id": 2}]],
        }


def _owner_read_fixture(test):
    @wraps(test)
    def run():
        with isolated_storage() as (database, _):
            with database.transaction() as session:
                session.add(User(username="alice", password_hash="fixture", status="approved"))
                session.add(CollectionOwner(collection_name="default", owner_username="alice"))
            with patch.object(chromadb_view, "_manager_user", return_value={"username": "alice"}):
                test()
    return run


@isolated_storage_test
def test_collection_list_route_does_not_require_a_request_query_parameter():
    app = FastAPI()
    app.include_router(chromadb_view.chroma_router)
    response = TestClient(app).post("/jxai/apijson/chromadb/collections", json={})
    assert response.status_code == 403, response.text


@_owner_read_fixture
def test_collection_list_uses_registered_scope_and_reads_counts_once():
    class FakeCollectionStore:
        list_calls = 0

        def list_collections_with_counts(self):
            self.list_calls += 1
            return [
                {"name": "default", "document_count": 2},
                {"name": "unregistered", "document_count": 1},
            ]

    store = FakeCollectionStore()
    with patch.object(chromadb_view, "get_chroma_db", return_value=store):
        response = asyncio.run(chromadb_view.list_collections(object()))
    assert store.list_calls == 1
    assert response["collections"] == [{"name": "default", "document_count": 2, "owner_username": "alice"}]


@isolated_storage_test
def test_collection_creation_does_not_forward_caller_chroma_server_options():
    calls = []

    class FakeCollectionStore:
        def list_collections_with_counts(self):
            return []

    def fake_get_chroma_db(name=None):
        calls.append(name)
        return FakeCollectionStore()

    originals = chromadb_view.get_chroma_db, chromadb_view._manager_user
    chromadb_view.get_chroma_db = fake_get_chroma_db
    chromadb_view._manager_user = lambda _request: None
    request = FakeRequest({
        "name": "safe_collection",
        "configuration": {"hnsw": {"max_neighbors": 10**12, "ef_construction": 10**12}},
        "embedding_function": {"repo_id": "attacker/model", "trust_remote_code": True},
    })
    try:
        response = asyncio.run(chromadb_view.create_collection(request))
    finally:
        chromadb_view.get_chroma_db, chromadb_view._manager_user = originals

    assert calls == [None, "safe_collection"]
    assert response["collection_name"] == "safe_collection"



@_owner_read_fixture
def test_query_can_enable_reranker_and_reassign_ranks():
    original_db = chromadb_view.open_existing_chroma_db
    original_reranker = chromadb_view.rerank_documents
    chromadb_view.open_existing_chroma_db = lambda _collection_name: FakeChroma()

    def fake_reranker(_query, hits, _top_n):
        return [{**hits[1], "rerank_score": 0.9}, {**hits[0], "rerank_score": 0.1}]

    chromadb_view.rerank_documents = fake_reranker
    try:
        response = asyncio.run(chromadb_view.query_documents(FakeRequest({
            "query_text": "查询",
            "n_results": 2,
            "use_reranker": True,
        })))
    finally:
        chromadb_view.open_existing_chroma_db = original_db
        chromadb_view.rerank_documents = original_reranker

    assert response["use_reranker"] is True
    assert [item["document"] for item in response["results"]] == ["高相关", "低相关"]
    assert [item["rank"] for item in response["results"]] == [1, 2]
    assert response["results"][0]["rerank_score"] == 0.9


@_owner_read_fixture
def test_query_reranker_is_disabled_by_default():
    original_db = chromadb_view.open_existing_chroma_db
    original_app_config = chromadb_view.get_app_config
    chromadb_view.open_existing_chroma_db = lambda _collection_name: FakeChroma()
    try:
        response = asyncio.run(chromadb_view.query_documents(FakeRequest({
            "query_text": "查询",
        })))
    finally:
        chromadb_view.open_existing_chroma_db = original_db

    assert response["use_reranker"] is False
    assert "rerank_score" not in response["results"][0]


@isolated_storage_test
def test_query_rejects_non_boolean_reranker_flag():
    try:
        asyncio.run(chromadb_view.query_documents(FakeRequest({
            "query_text": "查询",
            "use_reranker": "true",
        })))
    except Exception as exc:
        assert "use_reranker 必须是布尔值" in str(exc)
    else:
        raise AssertionError("expected invalid use_reranker to be rejected")


@_owner_read_fixture
def test_document_list_keyword_search_filters_id_content_and_metadata():
    class FakeListChroma:
        def get_all_documents(self):
            return {
                "ids": ["doc-a", "doc-b", "doc-c"],
                "documents": ["普通内容", "供电申请流程", "其他内容"],
                "metadatas": [{"type": "faq"}, {"type": "guide"}, {"tag": "供电"}],
            }

    original_db = chromadb_view.open_existing_chroma_db
    chromadb_view.open_existing_chroma_db = lambda _collection_name: FakeListChroma()
    try:
        response = asyncio.run(chromadb_view.get_all_documents(FakeRequest({
            "collection_name": "default",
            "search_mode": "keyword",
            "search_text": "供电",
            "page": 1,
            "page_size": 20,
        })))
    finally:
        chromadb_view.open_existing_chroma_db = original_db

    assert response["total"] == 2
    assert response["data"]["ids"] == ["doc-b", "doc-c"]


@_owner_read_fixture
def test_document_list_semantic_search_uses_vector_rank_and_paginates():
    class FakeSemanticChroma:
        def get_document_count(self):
            return 2

        def query_documents(self, _query_texts, n_results):
            assert n_results == 2
            return {
                "ids": [["doc-semantic", "doc-other"]],
                "documents": [["语义命中文档", "另一个文档"]],
                "metadatas": [[{"source": "faq"}, {"source": "guide"}]],
            }

    original_db = chromadb_view.open_existing_chroma_db
    chromadb_view.open_existing_chroma_db = lambda _collection_name: FakeSemanticChroma()
    try:
        response = asyncio.run(chromadb_view.get_all_documents(FakeRequest({
            "collection_name": "default",
            "search_mode": "semantic",
            "search_text": "如何办理",
            "page": 1,
            "page_size": 1,
        })))
    finally:
        chromadb_view.open_existing_chroma_db = original_db

    assert response["total"] == 2
    assert response["data"]["ids"] == ["doc-semantic"]
    assert response["data"]["documents"] == ["语义命中文档"]


@isolated_storage_test
def test_import_writes_eight_documents_per_batch_and_tracks_progress():
    class FakeRedis:
        def __init__(self):
            self.values = {}

        def get(self, key):
            return self.values.get(key)

        def set(self, key, value, ex):
            assert ex == import_runtime._IMPORT_TASK_TTL
            self.values[key] = value

    class FakeImportChroma:
        def __init__(self):
            self.added_batches = []
            self.deleted_ids = []
            self.events = []

        @property
        def embedding_token_limit(self):
            return 480

        def count_embedding_tokens(self, text):
            return len(text)

        def get_documents_by_ids(self, _ids):
            return {"ids": [], "documents": [], "metadatas": []}

        def get_documents_by_metadata(self, _where):
            return {"ids": ["stale-id"], "documents": [], "metadatas": []}

        def add_documents(self, documents, _ids, _metadatas):
            self.added_batches.append(documents)
            self.events.append("add")

        def delete_documents_by_ids(self, ids):
            self.deleted_ids.extend(ids)
            self.events.append("delete")

    task_id = "batch-progress-test"
    db = FakeImportChroma()
    original_parse = import_runtime.parse_document
    original_prepare = import_runtime.prepare_records
    original_db = import_runtime.get_chroma_db
    original_app_config = import_runtime.get_app_config
    original_redis = import_runtime.get_redis
    import_runtime.get_redis = lambda required=False: FakeRedis()
    task_store = import_runtime.get_redis()
    import_runtime.get_redis = lambda required=False: task_store
    import_runtime._create_import_task(task_id, {
        "status": "queued", "processed": 0, "total": 0,
        "imported": 0, "skipped": 0, "error": None,
    })
    import_runtime.parse_document = lambda *_args: ([{"document": str(index)} for index in range(18)], "txt")
    import_runtime.prepare_records = lambda records, *_args: [
        {"document": item["document"], "metadata": {}, "collection_name": "default"}
        for item in records
    ]
    import_runtime.get_chroma_db = lambda _collection_name: db
    import_runtime.get_app_config = lambda: {'import_batch_size': 8}
    try:
        import_runtime._run_import_task_sync(task_id, "test.txt", b"test", "default", 600, 30)
    finally:
        import_runtime.parse_document = original_parse
        import_runtime.prepare_records = original_prepare
        import_runtime.get_chroma_db = original_db
        import_runtime.get_app_config = original_app_config
        import_runtime.get_redis = original_redis

    task = json.loads(task_store.get(import_runtime._import_task_key(task_id)))
    assert [len(batch) for batch in db.added_batches] == [8, 8, 2]
    assert db.deleted_ids == ["stale-id"]
    assert db.events == ["add", "add", "add", "delete"]
    assert task["status"] == "completed"
    assert task["total"] == task["processed"] == task["imported"] == 18


@isolated_storage_test
def test_import_starts_a_non_daemon_process():
    class FakeProcess:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.started = False

        def start(self):
            self.started = True

        def is_alive(self):
            return True

    class FakeContext:
        def Process(self, **kwargs):
            process = FakeProcess(**kwargs)
            self.process = process
            return process

    context = FakeContext()
    original_context = import_runtime._IMPORT_PROCESS_CONTEXT
    original_processes = import_runtime._IMPORT_PROCESSES
    original_watcher = import_runtime._watch_import_process
    import_runtime._IMPORT_PROCESS_CONTEXT = context
    import_runtime._IMPORT_PROCESSES = {}
    import_runtime._watch_import_process = lambda *_args: None
    try:
        import_runtime._start_import_process('task-process', 'test.txt', b'test', 'default', 600, 30)
        process = context.process
        assert process.started is True
        assert process.kwargs['target'] is import_runtime._run_import_task_process
        assert process.kwargs['daemon'] is False
        assert import_runtime._IMPORT_PROCESSES['task-process'] is process
    finally:
        import_runtime._IMPORT_PROCESS_CONTEXT = original_context
        import_runtime._IMPORT_PROCESSES = original_processes
        import_runtime._watch_import_process = original_watcher


@isolated_storage_test
def test_import_persists_source_file_metadata_before_queueing_task():
    from io import BytesIO
    from starlette.datastructures import FormData, UploadFile

    class FormContext:
        async def __aenter__(self):
            return FormData([('file', UploadFile(BytesIO(b'content'), filename='guide.txt', headers=None))])

        async def __aexit__(self, *_args):
            return False

    class Request:
        headers = {'content-type': 'multipart/form-data; boundary=test'}
        cookies = {}

        def form(self):
            return FormContext()

    class Storage:
        def save_bytes(self, data, filename, media_type, **kwargs):
            assert data == b'content'
            assert kwargs['source'] == 'vector_import'
            assert kwargs['collection_name'] == 'default'
            return {'file_id': 'a' * 32, 'filename': filename, 'download_url': '/jxai/apijson/files/' + 'a' * 32 + '/download'}

        def delete_file(self, *_args, **_kwargs):
            return True

    task = {}
    originals = (
        chromadb_view._acquire_import_slot,
        chromadb_view._release_import_slot,
        chromadb_view._manager_user,
        chromadb_view._collection_write_check,
        chromadb_view.FileStorageService,
        chromadb_view._create_import_task,
        chromadb_view._start_import_process,
    )
    chromadb_view._acquire_import_slot = lambda _task_id: True
    chromadb_view._release_import_slot = lambda _task_id: None
    chromadb_view._manager_user = lambda _request: {'username': 'tester'}
    chromadb_view._collection_write_check = lambda *_args: None
    chromadb_view.FileStorageService = lambda: Storage()
    chromadb_view._create_import_task = lambda _task_id, value: task.update(value)
    chromadb_view._start_import_process = lambda *_args: None
    try:
        response = asyncio.run(chromadb_view.import_documents(Request()))
    finally:
        (
            chromadb_view._acquire_import_slot,
            chromadb_view._release_import_slot,
            chromadb_view._manager_user,
            chromadb_view._collection_write_check,
            chromadb_view.FileStorageService,
            chromadb_view._create_import_task,
            chromadb_view._start_import_process,
        ) = originals
    assert response.status_code == 202
    assert task['file_id'] == 'a' * 32
    assert task['file']['filename'] == 'guide.txt'
    assert task['collection_name'] == 'default'


@isolated_storage_test
def test_import_rejects_oversize_without_reading_whole_upload():
    from io import BytesIO
    from starlette.datastructures import FormData, UploadFile

    upload = UploadFile(BytesIO(b'12345'), filename='large.txt')
    original_read = upload.read
    read_sizes = []

    async def tracked_read(size=-1):
        read_sizes.append(size)
        return await original_read(size)

    upload.read = tracked_read

    class FormContext:
        async def __aenter__(self):
            return FormData([('file', upload)])

        async def __aexit__(self, *_args):
            return False

    class Request:
        headers = {}
        cookies = {}

        def form(self):
            return FormContext()

    original_limit = chromadb_view._import_max_file_bytes
    original_check = chromadb_view._collection_write_check
    chromadb_view._import_max_file_bytes = lambda: 4
    chromadb_view._collection_write_check = lambda *_args: None
    try:
        response = asyncio.run(chromadb_view.import_documents(Request()))
    finally:
        chromadb_view._import_max_file_bytes = original_limit
        chromadb_view._collection_write_check = original_check
    assert response.status_code == 400
    assert json.loads(response.body)['error'] == '上传文件超过大小限制'
    assert read_sizes == [5]


@isolated_storage_test
def test_import_rejects_legacy_word_before_saving_or_queueing():
    app = FastAPI()
    app.include_router(chromadb_view.chroma_router)
    with patch.object(chromadb_view, '_collection_write_check', return_value=None), \
            patch.object(chromadb_view, '_submit_import') as submit:
        response = TestClient(app).post('/jxai/apijson/chromadb/import',
            files={'file': ('manual.doc', b'legacy', 'application/msword')})
    assert response.status_code == 400
    assert '另存为 .docx' in response.json()['error']
    submit.assert_not_called()


@isolated_storage_test
def test_import_releases_slot_when_source_file_save_fails():
    from io import BytesIO
    from starlette.datastructures import FormData, UploadFile

    class FormContext:
        async def __aenter__(self):
            return FormData([('file', UploadFile(BytesIO(b'content'), filename='guide.txt', headers=None))])

        async def __aexit__(self, *_args):
            return False

    class Request:
        headers = {'content-type': 'multipart/form-data; boundary=test'}
        cookies = {}

        def form(self):
            return FormContext()

    class Storage:
        def save_bytes(self, *_args, **_kwargs):
            raise PermissionError('storage path is not writable')

    released = []
    originals = (
        chromadb_view._acquire_import_slot,
        chromadb_view._release_import_slot,
        chromadb_view._manager_user,
        chromadb_view._collection_write_check,
        chromadb_view.FileStorageService,
    )
    chromadb_view._acquire_import_slot = lambda _task_id: True
    chromadb_view._release_import_slot = lambda task_id: released.append(task_id)
    chromadb_view._manager_user = lambda _request: {'username': 'tester'}
    chromadb_view._collection_write_check = lambda *_args: None
    chromadb_view.FileStorageService = lambda: Storage()
    try:
        try:
            asyncio.run(chromadb_view.import_documents(Request()))
        except PermissionError as exc:
            assert str(exc) == 'storage path is not writable'
        else:
            raise AssertionError('PermissionError should propagate from source file storage')
    finally:
        (
            chromadb_view._acquire_import_slot,
            chromadb_view._release_import_slot,
            chromadb_view._manager_user,
            chromadb_view._collection_write_check,
            chromadb_view.FileStorageService,
        ) = originals

    assert released


@isolated_storage_test
def test_delete_document_can_sync_matching_vector_document():
    class Chroma:
        def __init__(self):
            self.deleted = None
            self.metadata_query = None

        def get_document_by_id(self, doc_id):
            return {'ids': [doc_id], 'metadatas': [{'source_import_key': chromadb_view._source_import_key('guide.txt', 'b' * 64)}]}

        def delete_document_by_id(self, doc_id):
            self.deleted = doc_id

        def get_documents_by_metadata(self, query):
            self.metadata_query = query
            return {'ids': []}

    class Storage:
        def __init__(self):
            self.deleted = []

        def list_files(self, **kwargs):
            assert kwargs['source'] == 'vector_import'
            assert kwargs['collection_name'] == 'knowledge'
            return {'files': [{'file_id': 'a' * 32, 'original_name': 'guide.txt', 'sha256': 'b' * 64}]}

        def delete_file(self, file_id, is_admin=False, preserve_common_download=False):
            self.deleted.append((file_id, is_admin, preserve_common_download))
            return True

    class Vector:
        def __init__(self):
            self.deleted = None

        def delete_documents(self, collection_name, ids):
            self.deleted = (collection_name, ids)
            return 1

    chroma = Chroma()
    vector = Vector()
    storage = Storage()
    original_db = chromadb_view.get_chroma_db
    original_vector = chromadb_view.VectorService
    original_check = chromadb_view._collection_write_check
    original_storage = chromadb_view.FileStorageService
    chromadb_view.get_chroma_db = lambda _name: chroma
    chromadb_view.VectorService = lambda: vector
    chromadb_view._collection_write_check = lambda *_args, **_kwargs: None
    chromadb_view.FileStorageService = lambda: storage
    try:
        response = asyncio.run(chromadb_view.del_document_by_id(FakeRequest({
            'collection_name': 'knowledge',
            'doc_id': 'doc-1',
            'sync_vector_document': True,
        })))
    finally:
        chromadb_view.get_chroma_db = original_db
        chromadb_view.VectorService = original_vector
        chromadb_view._collection_write_check = original_check
        chromadb_view.FileStorageService = original_storage

    assert chroma.deleted == 'doc-1'
    assert vector.deleted == ('knowledge', ['doc-1'])
    assert response['source_deleted'] == 1
    assert chroma.metadata_query == {'source_import_key': chromadb_view._source_import_key('guide.txt', 'b' * 64)}
    assert storage.deleted == [('a' * 32, True, True)]


@isolated_storage_test
def test_delete_import_file_uses_metadata_before_removing_source_file():
    class Chroma:
        def __init__(self):
            self.where = None
            self.deleted = None

        def get_documents_by_metadata(self, where):
            self.where = where
            if 'source_file_id' in where:
                return {'ids': []}
            return {
                'ids': ['chunk-1', 'chunk-2', 'new-file-chunk'],
                'metadatas': [{}, {}, {'source_file_id': 'c' * 32}],
            }

        def delete_documents_by_ids(self, ids):
            self.deleted = ids

    class Storage:
        def __init__(self):
            self.deleted = None

        def get_file(self, _file_id, allow_missing=False):
            return {
                'source': 'vector_import',
                'collection_name': 'knowledge',
                'original_name': 'guide.txt',
                'sha256': 'b' * 64,
                'common_download': False,
                'created_by': 'tester',
            }

        def delete_file(self, file_id, username=None, is_admin=False, preserve_common_download=False):
            self.deleted = (file_id, username, is_admin, preserve_common_download)
            return True

    chroma = Chroma()
    storage = Storage()
    originals = (
        chromadb_view.get_chroma_db,
        chromadb_view.FileStorageService,
        chromadb_view._manager_user,
        chromadb_view._collection_write_check,
    )
    chromadb_view.get_chroma_db = lambda _name: chroma
    chromadb_view.FileStorageService = lambda: storage
    chromadb_view._manager_user = lambda _request: {'username': 'tester', 'is_admin': False}
    chromadb_view._collection_write_check = lambda *_args: None
    try:
        response = asyncio.run(chromadb_view.delete_import_file(FakeRequest({
            'file_id': 'a' * 32,
            'collection_name': 'knowledge',
            'sync_documents': False,
        })))
    finally:
        (
            chromadb_view.get_chroma_db,
            chromadb_view.FileStorageService,
            chromadb_view._manager_user,
            chromadb_view._collection_write_check,
        ) = originals

    assert chroma.where == {
        'source_import_key': chromadb_view._source_import_key('guide.txt', 'b' * 64),
    }
    assert chroma.deleted == ['chunk-1', 'chunk-2']
    assert storage.deleted == ('a' * 32, 'tester', False, True)
    assert response['documents_deleted'] == 2


@isolated_storage_test
def test_import_watch_marks_crashed_process_failed():
    class FakeRedis:
        def __init__(self):
            self.values = {}

        def get(self, key):
            return self.values.get(key)

        def set(self, key, value, ex):
            self.values[key] = value

        def delete(self, key):
            self.values.pop(key, None)

    class CrashedProcess:
        exitcode = 9

        def join(self, timeout=None):
            return None

        def is_alive(self):
            return False

    redis_client = FakeRedis()
    original_redis = import_runtime.get_redis
    import_runtime.get_redis = lambda required=False: redis_client
    try:
        import_runtime._create_import_task('crashed-task', {
            'status': 'processing', 'processed': 0, 'total': 1,
            'imported': 0, 'skipped': 0, 'error': None,
        })
        redis_client.set(import_runtime._IMPORT_SLOT_KEY, 'crashed-task', ex=60)
        import_runtime._watch_import_process('crashed-task', CrashedProcess())
        task = json.loads(redis_client.get(import_runtime._import_task_key('crashed-task')))
        assert task['status'] == 'failed'
        assert 'exitcode=9' in task['error']
        assert redis_client.get(import_runtime._IMPORT_SLOT_KEY) is None
    finally:
        import_runtime.get_redis = original_redis


@isolated_storage_test
def test_abao_private_import_catalog_resume_retry_and_withdraw():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock, patch

    file_id = 'a' * 32
    file = {'file_id': file_id, 'source': 'vector_import', 'collection_name': 'abao_alice',
            'created_by': 'alice', 'original_name': 'guide.txt', 'created_at': '2026-11-18',
            'size_bytes': 5, 'download_url': '/download', 'media_type': 'text/plain'}
    storage = SimpleNamespace(list_files=Mock(return_value={'files': [file], 'total': 1}),
                              get_file=Mock(return_value=file), delete_file=Mock(return_value=True),
                              read_bytes=Mock(return_value=b'guide'))
    task = {'file_id': file_id, 'status': 'processing'}
    request = FakeRequest({})

    async def run():
        with patch.object(chromadb_view, '_file_storage', AsyncMock(return_value=storage)), \
                patch.object(chromadb_view, 'personal_collection_name', side_effect=lambda name: 'abao_' + name), \
                patch.object(chromadb_view, '_abao_ready_sources', return_value=set()), \
                patch.object(chromadb_view, '_active_legacy_import', return_value=None), \
                patch.object(chromadb_view, '_import_state_call', AsyncMock(return_value=task)), \
                patch.object(chromadb_view, '_import_option', AsyncMock(return_value=500)), \
                patch.object(chromadb_view, 'delete_source_index') as remove_index, \
                patch.object(chromadb_view, '_submit_import', AsyncMock(return_value={'status': 'queued'})) as submit:
            catalog = await chromadb_view.list_abao_imports('alice', 0)
            assert catalog['files'][0]['status'] == 'processing'
            assert storage.list_files.call_args.kwargs['created_by'] == 'alice'
            assert (await chromadb_view.change_abao_import(request, 'bob', file_id)).status_code == 404
            assert (await chromadb_view.change_abao_import(request, 'alice', file_id)).status_code == 409
            storage.delete_file.assert_not_called()
            task['status'] = 'failed'
            assert (await chromadb_view.change_abao_import(request, 'alice', file_id, retry=True))['status'] == 'queued'
            assert submit.await_args.kwargs['abao_username'] == 'alice'
            assert (await chromadb_view.change_abao_import(request, 'alice', file_id))['success']
            remove_index.assert_called_once_with(file_id, file, 'abao_alice', chromadb_view.open_existing_chroma_db)
            storage.delete_file.assert_called_once_with(file_id, username='alice', expected_source='vector_import')

    asyncio.run(run())


@isolated_storage_test
def test_abao_collection_scope_uses_login_even_with_conflicting_owner_records():
    from models.rag.scope import resolve_owner_scope
    from models.storage.database import get_database

    with get_database().transaction() as session:
        session.add_all([
            User(username="cdy", password_hash="fixture", status="approved"),
            User(username="bdaadm", password_hash="fixture", status="approved"),
            CollectionOwner(collection_name="abao_cdy", owner_username="cdy"),
            CollectionOwner(collection_name="abao_alice", owner_username="cdy"),
            CollectionOwner(collection_name="abao_bdaadm", owner_username="bdaadm"),
        ])
    names = ["abao_cdy", "abao_alice", "abao_bdaadm"]
    assert resolve_owner_scope("cdy", names).collections == ("abao_cdy",)
    assert resolve_owner_scope("bdaadm", names).collections == ("abao_bdaadm",)
    assert resolve_owner_scope(None, names).collections == ()


@isolated_storage_test
def test_personal_collection_entry_creates_and_returns_only_the_authenticated_users_default():
    from models.storage.database import get_database

    with get_database().transaction() as session:
        session.add(User(username="cdy", password_hash="fixture", status="approved"))
        session.add(CollectionOwner(collection_name="abao_alice", owner_username="alice"))

    names = {"default", "abao_alice"}

    class Store:
        def list_collections_with_counts(self):
            return [{"name": name, "document_count": 0} for name in sorted(names)]

    def get_store(name=None):
        if name:
            names.add(name)
        return Store()

    app = FastAPI()
    app.include_router(chromadb_view.chroma_router)
    client = TestClient(app)
    path = "/jxai/apijson/chromadb/collections/personal"
    with patch.object(chromadb_view, "_manager_user", return_value={"username": "cdy"}), \
            patch.object(chromadb_view, "get_chroma_db", side_effect=get_store):
        for _ in range(2):
            response = client.post(path, json={"username": "alice", "name": "abao_alice"})
            assert response.status_code == 200
            assert response.json()["default_collection"] == "abao_cdy"
            assert response.json()["collections"] == [
                {"name": "abao_cdy", "document_count": 0, "owner_username": "cdy"},
            ]
    with get_database().transaction() as session:
        assert session.get(CollectionOwner, "abao_cdy").owner_username == "cdy"


def test_vector_inventory_requires_admin_and_returns_selectable_entries():
    from types import SimpleNamespace

    request = SimpleNamespace(json=AsyncMock(return_value={"include_all": True}))
    visible = {"name": "default", "document_count": 2}
    internal = {"name": "jxai-internal-nl2sql-fields", "document_count": 13, "internal": True}
    private = {"name": "other_private", "document_count": 7}
    store = Mock()
    store.list_collections_with_counts.side_effect = lambda *, include_internal=False: (
        [visible, internal, private] if include_internal else [visible, private]
    )
    scope = SimpleNamespace(collections=("default",))
    with patch.object(chromadb_view, "_manager_user_async") as user, \
         patch.object(chromadb_view, "get_chroma_db", return_value=store), \
         patch.object(chromadb_view, "cached_summary", side_effect=lambda _key, _ttl, loader: loader()) as cache, \
         patch.object(chromadb_view, "resolve_owner_scope", return_value=scope):
        user.return_value = {"username": "alice", "is_admin": False}
        ordinary = asyncio.run(chromadb_view.list_collections(request))
        user.return_value = {"username": "admin", "is_admin": True}
        admin = asyncio.run(chromadb_view.list_collections(request))
    assert ordinary["collections"] == [{**visible, "owner_username": "alice"}]
    assert admin["collections"] == [
        {**visible, "owner_username": "admin"},
        internal,
        private,
    ]
    assert [call.args[0] for call in cache.call_args_list] == ["collections", "collections_inventory"]


def test_manager_admin_can_browse_modify_and_clear_internal_index():
    from types import SimpleNamespace

    name = 'jxai-internal-nl2sql-fields'
    db = Mock()
    db.get_all_documents.return_value = {'ids': ['a'], 'documents': ['birth_date DATE 出生日期'], 'metadatas': [{}]}
    db.get_documents_by_ids.return_value = {'metadatas': [{}]}
    request = SimpleNamespace(cookies={}, json=AsyncMock(return_value={
        'collection_name': name, 'documents': ['字段说明'], 'ids': ['a'], 'metadatas': [{}], 'name': name,
    }))
    with patch.object(chromadb_view, '_manager_user', return_value={'username': 'admin', 'is_admin': True}), \
         patch.object(chromadb_view, 'open_existing_chroma_db', return_value=db) as open_db, \
         patch.object(chromadb_view, 'delete_chroma_collection') as delete, \
         patch.object(chromadb_view, '_collection_owner', new_callable=AsyncMock), \
         patch.object(chromadb_view, '_delete_import_sources', new_callable=AsyncMock), \
         patch('models.rag.vector_sources.revoke_collection_sources'):
        result = asyncio.run(chromadb_view.get_all_documents(request))
        assert result['data']['documents'] == ['birth_date DATE 出生日期']
        assert asyncio.run(chromadb_view.update_documents(request))['success']
        assert asyncio.run(chromadb_view.del_all_documents(request))['success']
        assert asyncio.run(chromadb_view.delete_collection(request))['success']
        open_db.assert_called_with(name, allow_internal=True)
        db.update_documents.assert_called_once()
        db.delete_all_documents.assert_called_once()
        delete.assert_called_with(name, allow_internal=True)

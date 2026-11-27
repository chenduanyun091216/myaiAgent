"""Process coordination and task state for vector document imports."""

import hashlib
import logging
import multiprocessing
import os
import signal
import threading

from client.chromadb_client import get_chroma_db
from client.redis_client import get_redis
from config import config
from models.document_import.service import fit_prepared_records_to_token_limit, parse_document, prepare_records
from models.exceptions import InvalidRequestException
from models.manager.config import get_app_config
from models.vector import import_execution, import_process, import_tasks
from models.vector.source_cleanup import source_import_key as _source_import_key

logger = logging.getLogger(__name__)
_IMPORT_BATCH_SIZE = 4
_IMPORT_TASK_PREFIX = 'myai:chromadb:import:'
_IMPORT_TASK_TTL = 24 * 60 * 60
_IMPORT_SLOT_KEY = 'myai:chromadb:import:active'
_IMPORT_PROCESS_CONTEXT = multiprocessing.get_context('spawn')
_IMPORT_PROCESSES = {}
_IMPORT_WATCHERS = {}
_IMPORT_PROCESSES_LOCK = threading.Lock()
_IMPORT_ACCEPTING = {'value': True}


def _import_batch_size():
    return int(get_app_config().get('import_batch_size', _IMPORT_BATCH_SIZE))


def _import_task_timeout():
    return int(get_app_config().get('import_task_timeout', config.IMPORT_TASK_TIMEOUT))


def _import_task_key(task_id):
    return import_tasks.task_key(task_id, _IMPORT_TASK_PREFIX)


def _get_import_task(task_id):
    if os.getenv('MYAI_PROCESS_ROLE') in {'web', 'job'}:
        from models.vector.import_queue import get_task
        return get_task(task_id)
    return import_tasks.get_task(
        task_id, redis_getter=get_redis, key=_import_task_key, logger=logger,
    )


def _create_import_task(task_id, task, *, chunk_size=None, chunk_overlap=None):
    if os.getenv('MYAI_PROCESS_ROLE') in {'web', 'job'}:
        from models.vector.import_queue import create_task
        return create_task(task_id, task, chunk_size, chunk_overlap)
    return import_tasks.create_task(
        task_id, task, redis_getter=get_redis, key=_import_task_key, ttl=_IMPORT_TASK_TTL,
    )


def _acquire_import_slot(task_id):
    return import_tasks.acquire_slot(
        task_id, redis_getter=get_redis, slot_key=_IMPORT_SLOT_KEY,
        timeout=_import_task_timeout,
    )


def _release_import_slot(task_id):
    return import_tasks.release_slot(
        task_id, redis_getter=get_redis, slot_key=_IMPORT_SLOT_KEY,
    )


def _mark_import_task_failed(task_id, error):
    return import_tasks.mark_task_failed(
        task_id, error, get_current=_get_import_task,
        update=_update_import_task, release=_release_import_slot,
    )


def _update_import_task(task_id, **updates):
    if updates.get("status") == "failed":
        task = _get_import_task(task_id) or {}
        if task.get("file_id"):
            from models.rag.vector_sources import revoke_source
            revoke_source(task["file_id"], pending_only=True)
    if os.getenv('MYAI_PROCESS_ROLE') in {'web', 'job'}:
        from models.vector.import_queue import update_task
        return update_task(task_id, **updates)
    return import_tasks.update_task(
        task_id, updates, get_current=_get_import_task, redis_getter=get_redis,
        key=_import_task_key, ttl=_IMPORT_TASK_TTL, logger=logger,
    )


def _start_import_process(task_id, filename, file_data, collection_name, chunk_size, chunk_overlap):
    return import_process.start_import_process(
        task_id, filename, file_data, collection_name, chunk_size, chunk_overlap,
        process_context=_IMPORT_PROCESS_CONTEXT,
        worker=_run_import_task_process,
        processes=_IMPORT_PROCESSES,
        lock=_IMPORT_PROCESSES_LOCK,
        watcher=_watch_import_process,
        thread_factory=threading.Thread,
        watchers=_IMPORT_WATCHERS,
        accepting=_IMPORT_ACCEPTING,
    )


def _watch_import_process(task_id, process):
    return import_process.watch_import_process(
        task_id, process,
        timeout_getter=_import_task_timeout,
        mark_failed=_mark_import_task_failed,
        processes=_IMPORT_PROCESSES,
        lock=_IMPORT_PROCESSES_LOCK,
        logger=logger,
        watchers=_IMPORT_WATCHERS,
    )


def _stop_import_processes():
    return import_process.stop_import_processes(
        _IMPORT_PROCESSES, _IMPORT_WATCHERS, _IMPORT_PROCESSES_LOCK,
        mark_failed=_mark_import_task_failed, logger=logger, accepting=_IMPORT_ACCEPTING,
    )


def _start_import_processes():
    return import_process.start_import_processes(_IMPORT_ACCEPTING, _IMPORT_PROCESSES_LOCK)


def _stable_document_id(file_hash, index, document):
    document_hash = hashlib.sha256(document.encode('utf-8')).hexdigest()[:16]
    return f"upload-{file_hash[:16]}-{index + 1}-{document_hash}"


def _metadata_without_timestamp(metadata):
    return {key: value for key, value in (metadata or {}).items() if key != '_manager_created_at'}


def _run_import_task_sync(task_id, filename, file_data, collection_name, chunk_size, chunk_overlap):
    return import_execution.run_import_task_sync(
        task_id, filename, file_data, collection_name, chunk_size, chunk_overlap,
        update_task=_update_import_task,
        parse_document=parse_document,
        prepare_records=prepare_records,
        get_chroma_db=get_chroma_db,
        fit_prepared_records_to_token_limit=fit_prepared_records_to_token_limit,
        import_batch_size=_import_batch_size,
        stable_document_id=_stable_document_id,
        make_source_import_key=_source_import_key,
        metadata_without_timestamp=_metadata_without_timestamp,
        invalid_request_exception=InvalidRequestException,
        task_logger=logger,
        source_file_id=(_get_import_task(task_id) or {}).get("file_id"),
    )


def _run_import_task_process(task_id, filename, file_data, collection_name, chunk_size, chunk_overlap):
    return import_process.run_import_worker(
        task_id, filename, file_data, collection_name, chunk_size, chunk_overlap,
        timeout_getter=_import_task_timeout,
        run_sync=_run_import_task_sync,
        invalid_request_exception=InvalidRequestException,
        update_task=_update_import_task,
        release_slot=_release_import_slot,
        logger=logger,
        signal_module=signal,
    )

"""Vector document import execution, separated from HTTP route orchestration."""

import hashlib
import time

from models.document_import.diagnostics import chunk_diagnostics, describe_chunking
from models.document_import.limits import check_chunk_count
from models.rag.scope import PUBLIC_COLLECTIONS
from models.rag.publication import prepare_knowledge_parents
from models.rag.vector_sources import require_pending_source, publish_source, start_source


def run_import_task_sync(
    task_id, filename, file_data, collection_name, chunk_size, chunk_overlap, *,
    update_task, parse_document, prepare_records, get_chroma_db,
    fit_prepared_records_to_token_limit, import_batch_size, stable_document_id,
    make_source_import_key, metadata_without_timestamp, invalid_request_exception, task_logger, source_file_id=None,
):
    started_at = time.perf_counter()
    file_hash = hashlib.sha256(file_data).hexdigest()
    update_task(task_id, status='processing', started_at=time.time())
    task_logger.info("rag stage=ingest_start entry=vector task_id=%s file_id=%s bytes=%d chunk_size=%d overlap=%d",
                task_id, source_file_id, len(file_data), chunk_size, chunk_overlap)
    records, file_type = parse_document(filename, file_data, chunk_size, chunk_overlap)
    task_logger.info("rag stage=parse entry=vector task_id=%s format=%s records=%d elapsed_ms=%.1f",
                task_id, file_type, len(records), (time.perf_counter() - started_at) * 1000)
    prepared = prepare_records(records, filename, file_type, collection_name)
    if any(item["collection_name"] in PUBLIC_COLLECTIONS for item in prepared):
        raise invalid_request_exception("请通过知识库导入资料")
    if any(item["collection_name"] != collection_name for item in prepared):
        raise invalid_request_exception("文件中的目标集合必须与导入时选定的集合一致")
    db_by_collection = {}
    token_bounded = []
    for item in prepared:
        target_collection = item['collection_name']
        if target_collection not in db_by_collection:
            db_by_collection[target_collection] = get_chroma_db(target_collection)
        db = db_by_collection[target_collection]
        token_bounded.extend(fit_prepared_records_to_token_limit(
            [item], db.count_embedding_tokens, db.embedding_token_limit, chunk_overlap,
        ))
        check_chunk_count(len(token_bounded))
    prepared = token_bounded
    parents = {}
    if source_file_id:
        start_source(source_file_id, collection_name)
        for record in prepared:
            record['metadata']['file_id'] = source_file_id
        prepared, parents = prepare_knowledge_parents(prepared)
    source_import_key = make_source_import_key(filename, file_hash)
    for index, item in enumerate(prepared):
        item['metadata']['chunk_index'] = index
        item['metadata']['source_hash'] = file_hash
        item['metadata']['source_import_key'] = source_import_key
        if source_file_id:
            item['metadata']['source_file_id'] = source_file_id
            item['metadata']['source_managed'] = True
        item['id'] = stable_document_id(source_file_id or file_hash, index, item['document'])
    collections = sorted({record['collection_name'] for record in prepared})
    update_task(task_id, total=len(prepared), collections=collections)
    strategies, warnings, token_parts = chunk_diagnostics(prepared)
    task_logger.info("rag stage=chunk entry=vector task_id=%s chunks=%d strategies=%s warnings=%d "
                     "token_parts=%d parents=%d elapsed_ms=%.1f | %s",
                     task_id, len(prepared), strategies, warnings, token_parts, len(parents),
                     (time.perf_counter() - started_at) * 1000,
                     describe_chunking(strategies, warnings, token_parts, len(parents)))
    if not prepared:
        raise invalid_request_exception('文件中没有可导入的 document 内容')

    imported = skipped = processed = 0
    for target_collection in collections:
        batch = [record for record in prepared if record['collection_name'] == target_collection]
        task_logger.info("rag stage=index_write entry=vector task_id=%s documents=%d", task_id, len(batch))
        db = db_by_collection[target_collection]
        source_documents = db.get_documents_by_metadata(
            {'source_file_id': source_file_id} if source_file_id else {'source_import_key': source_import_key},
        )
        legacy_documents = {} if source_file_id else db.get_documents_by_metadata({'source_file': filename})
        legacy_id_prefix = f'upload-{file_hash[:16]}-'
        current_ids = {item['id'] for item in batch}
        source_ids = set(source_documents.get('ids') or [])
        source_ids.update(existing_id for existing_id in (legacy_documents.get('ids') or [])
                          if existing_id.startswith(legacy_id_prefix))
        stale_ids = [existing_id for existing_id in source_ids if existing_id not in current_ids]
        existing = db.get_documents_by_ids([item['id'] for item in batch])
        existing_map = {}
        for index, existing_id in enumerate(existing.get('ids') or []):
            existing_map[existing_id] = {
                'document': (existing.get('documents') or [])[index],
                'metadata': (existing.get('metadatas') or [])[index],
            }
        pending = []
        for item in batch:
            old = existing_map.get(item['id'])
            if old and old['document'] == item['document'] and metadata_without_timestamp(old['metadata']) == item['metadata']:
                skipped += 1
            else:
                pending.append(item)
        task_logger.info("文档去重完成：task_id=%s collection=%s unchanged=%d pending=%d",
                    task_id, target_collection, len(batch) - len(pending), len(pending))
        created_at = time.time_ns()
        batch_size = import_batch_size()
        for start in range(0, len(pending), batch_size):
            chunk = pending[start:start + batch_size]
            end = start + len(chunk)
            task_logger.debug("Chroma 批次写入开始：task_id=%s collection=%s batch_pending=%d-%d/%d",
                        task_id, target_collection, start + 1, end, len(pending))
            if source_file_id:
                require_pending_source(source_file_id, target_collection)
            db.add_documents(
                [item['document'] for item in chunk],
                [item['id'] for item in chunk],
                [dict(item['metadata'], _manager_created_at=created_at + start + index)
                 for index, item in enumerate(chunk)],
            )
            imported += len(chunk)
            processed += len(chunk)
            update_task(task_id, processed=processed, imported=imported, skipped=skipped)
            task_logger.debug("Chroma 批次写入完成：task_id=%s collection=%s batch_pending=%d-%d/%d imported=%d skipped=%d elapsed_ms=%.1f",
                        task_id, target_collection, start + 1, end, len(pending), imported, skipped,
                        (time.perf_counter() - started_at) * 1000)
        processed += len(batch) - len(pending)
        if source_file_id:
            expected = [record["id"] for record in batch]
            for start in range(0, len(expected), batch_size):
                segment = expected[start:start + batch_size]
                if set(db.get_documents_by_ids(segment).get("ids") or []) != set(segment):
                    raise RuntimeError("向量文件索引批次校验失败")
        db.delete_documents_by_ids(stale_ids)
        update_task(task_id, processed=processed, imported=imported, skipped=skipped)
    if source_file_id:
        from models.rag.index import invalidate_rag_index
        invalidate_rag_index(collection_name, required=True)
        publish_source(source_file_id, collection_name, parents)
    update_task(task_id, status='completed', processed=len(prepared), imported=imported, skipped=skipped)

    task_logger.info("rag stage=publish entry=vector task_id=%s status=completed imported=%d skipped=%d elapsed_ms=%.1f",
                     task_id, imported, skipped, (time.perf_counter() - started_at) * 1000)

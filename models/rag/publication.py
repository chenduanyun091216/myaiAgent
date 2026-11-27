"""Current knowledge fragments and retryable index cleanup."""

import hashlib
import json
import uuid
from datetime import datetime, timedelta

from sqlalchemy import DateTime, JSON, String, delete, select
from sqlalchemy.orm import mapped_column

from models.storage.database import Base


class KnowledgePublication(Base):
    __tablename__ = "myai_rag_knowledge_publication"

    item_id = mapped_column(String(32), primary_key=True)
    revision = mapped_column(String(32), nullable=False)


class KnowledgeParent(Base):
    __tablename__ = "myai_rag_knowledge_parent"

    item_id = mapped_column(String(32), primary_key=True)
    revision = mapped_column(String(32), primary_key=True)
    parent_id = mapped_column(String(32), primary_key=True, comment="父块编号")
    chunks = mapped_column(JSON, nullable=False, comment="按来源顺序保存的父块片段")


def prepare_knowledge_parents(records):
    """Group only located records from the same attachment and section or table."""
    prepared = [{**record, "metadata": dict(record["metadata"])} for record in records]
    groups = {}
    for index, record in enumerate(prepared):
        metadata = record["metadata"]
        file_id = metadata.get("file_id")
        path = metadata.get("hierarchy_path")
        table = metadata.get("table_number")
        if file_id and (path or table is not None):
            groups.setdefault((file_id, path, table, metadata.get("slide_number")), []).append(index)
    parents = {}
    for indexes in groups.values():
        if len(indexes) < 2:
            continue
        parent_id = str(indexes[0])
        parents[parent_id] = {str(index): prepared[index]["document"] for index in indexes}
        for index in indexes:
            prepared[index]["metadata"]["parent_id"] = parent_id
    return prepared, parents


def save_knowledge_parents(session, item_id, revision, parents):
    for parent_id, chunks in parents.items():
        session.merge(KnowledgeParent(item_id=item_id, revision=revision, parent_id=parent_id, chunks=chunks))


def delete_knowledge_parents(session, item_id, revision=None):
    statement = delete(KnowledgeParent).where(KnowledgeParent.item_id == item_id)
    if revision is not None:
        statement = statement.where(KnowledgeParent.revision == revision)
    session.execute(statement)


class KnowledgeCleanup(Base):
    __tablename__ = "myai_rag_knowledge_cleanup"

    id = mapped_column(String(32), primary_key=True)
    collection = mapped_column(String(90), nullable=False)
    item_id = mapped_column(String(32), nullable=False)
    chunk_ids = mapped_column(JSON, nullable=True)
    retry_at = mapped_column(DateTime, nullable=False, index=True)


def enqueue_knowledge_cleanup(session, collection, item_id, chunk_ids=None):
    session.add(KnowledgeCleanup(id=uuid.uuid4().hex, collection=collection,
                                 item_id=item_id, chunk_ids=chunk_ids, retry_at=datetime.now()))


def process_knowledge_cleanup(database, open_collection):
    """Delete one retired attempt. Duplicate deliveries are safe."""
    with database.transaction() as session:
        task = session.scalar(select(KnowledgeCleanup).where(
            KnowledgeCleanup.retry_at <= datetime.now(),
        ).order_by(KnowledgeCleanup.retry_at, KnowledgeCleanup.id).limit(1).with_for_update())
        if task is None:
            return False
        task.retry_at = datetime.now() + timedelta(seconds=60)
        task_id, collection, item_id, ids = task.id, task.collection, task.item_id, task.chunk_ids
    db = open_collection(collection)
    if ids is None:
        ids = db.get_documents_by_metadata({"item_id": item_id}).get("ids") or []
    db.delete_documents_by_ids(ids)
    with database.transaction() as session:
        task = session.get(KnowledgeCleanup, task_id)
        if task is not None:
            session.delete(task)
    return True


CURRENT_PARENT = "current"


def write_knowledge_chunks(db, item_id, records, metadata, *, batch_size=16):
    """Replace fragments by stable item ID while the item is unpublished."""
    existing = db.get_documents_by_metadata({"item_id": item_id}).get("ids") or []
    db.delete_documents_by_ids(existing)
    fingerprint = hashlib.sha256(json.dumps(
        [records, metadata], ensure_ascii=False, sort_keys=True,
    ).encode()).hexdigest()[:32]
    ids = [f"kb-{item_id}-{index}" for index in range(len(records))]
    try:
        for start in range(0, len(ids), batch_size):
            end = start + batch_size
            batch = records[start:end]
            db.add_documents(
                [record["document"] for record in batch],
                ids[start:end],
                [
                    {**metadata, **record["metadata"], "item_id": item_id,
                     "chunk_index": start + offset, "index_fingerprint": fingerprint,
                     "content_hash": hashlib.sha256(record["document"].encode()).hexdigest()}
                    for offset, record in enumerate(batch)
                ],
            )
            if set(db.get_documents_by_ids(ids[start:end]).get("ids") or []) != set(ids[start:end]):
                raise RuntimeError("知识索引批次校验失败")
        from models.rag.index import invalidate_rag_index
        if metadata.get("collection_name"):
            invalidate_rag_index(metadata["collection_name"], required=True)
    except Exception:
        try:
            db.delete_documents_by_ids(ids)
        except Exception:
            # Failed items stay unpublished. A retry clears fragments before writing.
            pass
        raise
    return fingerprint


def save_current_fingerprint(session, item_id, fingerprint):
    # Reuse the existing visibility column for one content identity. No history is stored.
    session.merge(KnowledgePublication(item_id=item_id, revision=fingerprint))

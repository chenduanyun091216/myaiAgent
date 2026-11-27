"""Visibility and cleanup for file-backed vector imports."""

from datetime import datetime, timedelta

from chromadb.errors import InvalidCollectionException
from sqlalchemy import DateTime, String, select
from sqlalchemy.orm import mapped_column

from models.rag.publication import delete_knowledge_parents, save_knowledge_parents
from models.storage.database import Base, get_database


class VectorSource(Base):
    __tablename__ = "myai_rag_vector_source"

    file_id = mapped_column(String(32), primary_key=True)
    collection = mapped_column(String(90), nullable=False, index=True)
    status = mapped_column(String(16), nullable=False)
    retry_at = mapped_column(DateTime, nullable=True)


def start_source(file_id, collection):
    with get_database().transaction() as session:
        row = session.get(VectorSource, file_id, with_for_update=True)
        if row is None:
            session.add(VectorSource(file_id=file_id, collection=collection, status="pending"))
        elif row.status != "pending" or row.collection != collection:
            raise ValueError("文件索引任务已结束，请重新上传文件")


def require_pending_source(file_id, collection):
    with get_database().transaction() as session:
        row = session.get(VectorSource, file_id)
        if row is None or row.status != "pending" or row.collection != collection:
            raise ValueError("文件索引任务已撤回")


def publish_source(file_id, collection, parents):
    with get_database().transaction() as session:
        row = session.get(VectorSource, file_id, with_for_update=True)
        if row is None or row.status != "pending" or row.collection != collection:
            raise ValueError("文件索引任务已撤回")
        save_knowledge_parents(session, file_id, "vector", parents)
        row.status = "ready"


def revoke_source(file_id, *, pending_only=False):
    with get_database().transaction() as session:
        row = session.get(VectorSource, file_id, with_for_update=True)
        if row is not None and (not pending_only or row.status in {"pending", "cleanup", "revoked"}):
            row.status = "cleanup"
            row.retry_at = datetime.now()
            delete_knowledge_parents(session, file_id, "vector")


def revoke_collection_sources(collection):
    with get_database().transaction() as session:
        rows = session.scalars(select(VectorSource).where(
            VectorSource.collection == collection,
            VectorSource.status.in_(("ready", "pending")),
        ).with_for_update())
        for row in rows:
            row.status = "cleanup"
            row.retry_at = datetime.now()
            delete_knowledge_parents(session, row.file_id, "vector")


def cleanup_one_source(open_collection):
    with get_database().transaction() as session:
        row = session.scalar(select(VectorSource).where(
            VectorSource.status == "cleanup", VectorSource.retry_at <= datetime.now(),
        ).order_by(VectorSource.retry_at).limit(1).with_for_update())
        if row is None:
            return False
        file_id, collection = row.file_id, row.collection
        row.retry_at = datetime.now() + timedelta(seconds=60)
    try:
        db = open_collection(collection)
    except InvalidCollectionException:
        db = None
    if db is not None:
        ids = db.get_documents_by_metadata({"source_file_id": file_id}).get("ids") or []
        db.delete_documents_by_ids(ids)
    with get_database().transaction() as session:
        row = session.get(VectorSource, file_id, with_for_update=True)
        if row and row.status == "cleanup":
            row.status = "revoked"
            row.retry_at = None
    # Retain a tombstone so a late import cannot publish or reuse this file ID.
    return True


def ready_vector_sources(database, collections):
    with database.transaction() as session:
        rows = session.execute(select(VectorSource.collection, VectorSource.file_id).where(
            VectorSource.collection.in_(collections), VectorSource.status == "ready",
        )).all()
    result = {collection: set() for collection in collections}
    for collection, file_id in rows:
        result[collection].add(file_id)
    return result


def vector_chunk_visible(metadata, ready):
    metadata = metadata if isinstance(metadata, dict) else {}
    return not metadata.get("source_managed") or metadata.get("source_file_id") in ready

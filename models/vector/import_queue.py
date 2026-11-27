"""Durable import state for the single-container multi-worker mode."""

import json
from datetime import datetime, timedelta

from sqlalchemy import DateTime, String, Text, delete, select, update
from sqlalchemy.orm import mapped_column

from models.storage.database import Base, get_database

_TASK_TTL = 24 * 60 * 60


class VectorImportTask(Base):
    __tablename__ = 'myai_vector_import_task'
    task_id = mapped_column(String(32), primary_key=True)
    status = mapped_column(String(20), nullable=False)
    task_json = mapped_column(Text, nullable=False)
    owner_id = mapped_column(String(64), nullable=True)
    claimed_at = mapped_column(DateTime, nullable=True)
    chunk_size = mapped_column(String(12), nullable=False, default='0')
    chunk_overlap = mapped_column(String(12), nullable=False, default='0')
    created_at = mapped_column(DateTime, nullable=False, default=datetime.now)
    updated_at = mapped_column(DateTime, nullable=False, default=datetime.now)


def create_task(task_id, task, chunk_size, chunk_overlap, *, storage=None):
    with (storage or get_database()).transaction() as session:
        session.add(VectorImportTask(task_id=task_id, status=task['status'],
                                     task_json=json.dumps(task, ensure_ascii=False),
                                     chunk_size=str(chunk_size), chunk_overlap=str(chunk_overlap)))


def get_task(task_id, *, storage=None):
    with (storage or get_database()).transaction() as session:
        row = session.get(VectorImportTask, task_id)
        if row is None or row.updated_at < datetime.now() - timedelta(seconds=_TASK_TTL):
            return None
        return json.loads(row.task_json)


def update_task(task_id, *, storage=None, **changes):
    with (storage or get_database()).transaction() as session:
        row = session.get(VectorImportTask, task_id, with_for_update=True)
        if row is None:
            return
        if row.status in {'completed', 'failed'}:
            return
        task = json.loads(row.task_json)
        task.update(changes)
        row.task_json = json.dumps(task, ensure_ascii=False)
        row.status = task['status']
        row.updated_at = datetime.now()


def file_has_active_import(file_id):
    with get_database().transaction() as session:
        tasks = session.scalars(select(VectorImportTask.task_json).where(
            VectorImportTask.status.in_(("queued", "processing")),
        ))
        return any(json.loads(task).get("file_id") == file_id for task in tasks)


def claim_next(owner_id):
    with get_database().transaction() as session:
        ids = session.scalars(select(VectorImportTask.task_id)
                              .where(VectorImportTask.status == 'queued', VectorImportTask.owner_id.is_(None))
                              .order_by(VectorImportTask.created_at).limit(10)).all()
    for task_id in ids:
        with get_database().transaction() as session:
            changed = session.execute(update(VectorImportTask)
                                      .where(VectorImportTask.task_id == task_id,
                                             VectorImportTask.status == 'queued',
                                             VectorImportTask.owner_id.is_(None))
                                      .values(owner_id=owner_id, claimed_at=datetime.now())).rowcount
        if changed == 1:
            with get_database().transaction() as session:
                row = session.get(VectorImportTask, task_id)
                return task_id, json.loads(row.task_json), int(row.chunk_size), int(row.chunk_overlap)
    return None


def fail_stale(timeout_seconds, mark_failed):
    cutoff = datetime.now() - timedelta(seconds=timeout_seconds + 30)
    with get_database().transaction() as session:
        ids = session.scalars(select(VectorImportTask.task_id)
                              .where(VectorImportTask.status.in_(['queued', 'processing']),
                                     VectorImportTask.owner_id.is_not(None),
                                     VectorImportTask.claimed_at < cutoff)).all()
    for task_id in ids:
        mark_failed(task_id, '导入进程超时或已退出')


def prune_expired():
    cutoff = datetime.now() - timedelta(days=7)
    with get_database().transaction() as session:
        session.execute(delete(VectorImportTask)
                        .where(VectorImportTask.status.in_(['completed', 'failed']),
                               VectorImportTask.updated_at < cutoff))


def requeue_failed(task_id):
    """Retry failures that occurred before a managed source started writing."""
    with get_database().transaction() as session:
        row = session.get(VectorImportTask, task_id, with_for_update=True)
        if row is None or row.status != 'failed':
            return False
        task = json.loads(row.task_json)
        if not task.get('file_id'):
            return False
        from models.rag.vector_sources import VectorSource
        if session.get(VectorSource, task['file_id']) is not None:
            # After write starts, re-upload with a new file ID to fence out the old job.
            return False
        task.update(status='queued', processed=0, imported=0, skipped=0,
                    error=None, started_at=None)
        row.task_json = json.dumps(task, ensure_ascii=False)
        row.status = 'queued'
        row.owner_id = None
        row.claimed_at = None
        row.updated_at = datetime.now()
        return True

"""Durable AI SQL index build claims for the multi-worker container."""

from datetime import datetime, timedelta

from sqlalchemy import DateTime, Integer, String, delete, select, update
from sqlalchemy.orm import mapped_column

from models.storage.database import Base, get_database


class AiSqlBuildTask(Base):
    __tablename__ = 'myai_ai_sql_build_task'
    token = mapped_column(String(32), primary_key=True)
    database_name = mapped_column(String(20), nullable=False)
    epoch = mapped_column(Integer, nullable=False)
    status = mapped_column(String(20), nullable=False)
    owner_id = mapped_column(String(64), nullable=True)
    created_at = mapped_column(DateTime, nullable=False, default=datetime.now)
    finished_at = mapped_column(DateTime, nullable=True)


def enqueue(database_name, token, epoch, *, storage=None):
    with (storage or get_database()).transaction() as session:
        session.add(AiSqlBuildTask(token=token, database_name=database_name,
                                   epoch=epoch, status='queued'))


async def aenqueue(database_name, token, epoch):
    from models.storage.database import get_async_database
    from models.storage.async_operation import run_orm_operation
    return await run_orm_operation(get_async_database(), lambda storage:
        enqueue(database_name, token, epoch, storage=storage))


def fail_previous_owner(owner_id):
    with get_database().transaction() as session:
        session.execute(update(AiSqlBuildTask)
                        .where(AiSqlBuildTask.status == 'running',
                               AiSqlBuildTask.owner_id != owner_id)
                        .values(status='failed', finished_at=datetime.now()))


def claim_next(owner_id):
    with get_database().transaction() as session:
        tokens = session.scalars(select(AiSqlBuildTask.token)
                                 .where(AiSqlBuildTask.status == 'queued')
                                 .order_by(AiSqlBuildTask.created_at).limit(10)).all()
    for token in tokens:
        with get_database().transaction() as session:
            changed = session.execute(update(AiSqlBuildTask)
                                      .where(AiSqlBuildTask.token == token,
                                             AiSqlBuildTask.status == 'queued')
                                      .values(status='running', owner_id=owner_id)).rowcount
        if changed == 1:
            with get_database().transaction() as session:
                row = session.get(AiSqlBuildTask, token)
                return row.database_name, row.token, row.epoch
    return None


def finish(token, owner_id, status):
    with get_database().transaction() as session:
        session.execute(update(AiSqlBuildTask)
                        .where(AiSqlBuildTask.token == token,
                               AiSqlBuildTask.owner_id == owner_id,
                               AiSqlBuildTask.status == 'running')
                        .values(status=status, finished_at=datetime.now()))


def prune_expired():
    cutoff = datetime.now() - timedelta(days=7)
    with get_database().transaction() as session:
        session.execute(delete(AiSqlBuildTask)
                        .where(AiSqlBuildTask.status.in_(['completed', 'failed']),
                               AiSqlBuildTask.finished_at < cutoff))

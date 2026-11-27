"""Durable periodic data strategy jobs for the multi-worker container."""

import logging
import os
import threading
import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, Integer, String, func, insert, select, update
from sqlalchemy.orm import mapped_column

from models.storage.database import Base, get_database
from models.storage.expressions import date_offset
from config import config


class StrategyJob(Base):
    __tablename__ = 'myai_strategy_job'
    __table_args__ = (Index('idx_strategy_job_status_created', 'status', 'created_at'), Base.__table_args__)
    id = mapped_column(String(32), primary_key=True)
    kind = mapped_column(String(20), nullable=False)
    strategy_id = mapped_column(BigInteger().with_variant(Integer(), 'sqlite'), nullable=False)
    status = mapped_column(String(20), nullable=False)
    owner_id = mapped_column(String(64), nullable=True)
    token = mapped_column(String(32), nullable=True)
    heartbeat_at = mapped_column(DateTime, nullable=True)
    lease_until = mapped_column(DateTime, nullable=True)
    created_at = mapped_column(DateTime, nullable=False, default=datetime.now)
    finished_at = mapped_column(DateTime, nullable=True)


def enqueue(orm, kind, strategy_id):
    job_id = uuid.uuid4().hex
    changed = orm.execute_update(insert(StrategyJob).values(
        id=job_id, kind=kind, strategy_id=strategy_id, status='queued'))
    if changed != 1:
        raise RuntimeError('创建周期策略任务失败')
    return job_id


def run_manual(service, kind, strategy_id):
    if os.getenv('MYAI_PROCESS_ROLE') != 'web':
        if service._claim_manual_strategy(strategy_id):
            return service.run_strategy(strategy_id)
        return None

    job_id, token = uuid.uuid4().hex, uuid.uuid4().hex
    with service.orm.transaction():
        if not service._claim_manual_strategy(strategy_id):
            return None
        changed = service.orm.execute_update(insert(StrategyJob).values(
            id=job_id, token=token, owner_id=job_id, kind='manual_' + kind,
            strategy_id=strategy_id, status='running', heartbeat_at=func.current_timestamp(),
            lease_until=date_offset(func.current_timestamp(), config.MULTIWORKER_JOB_LEASE_SECONDS, 'SECOND')))
        if changed != 1:
            raise RuntimeError('保存手动策略租约失败')

    stopped = threading.Event()

    def renew():
        while not stopped.wait(config.MULTIWORKER_JOB_LEASE_SECONDS / 3):
            try:
                if not heartbeat_owned(job_id):
                    return
            except Exception:
                logging.getLogger(__name__).exception('手动策略续租失败: job_id=%s', job_id)

    heartbeat = threading.Thread(target=renew, daemon=True)
    heartbeat.start()
    try:
        return service.run_strategy(strategy_id, (job_id, token), trigger_type='manual')
    finally:
        stopped.set()
        heartbeat.join()


def claim_next(owner_id):
    with get_database().transaction() as session:
        ids = session.scalars(select(StrategyJob.id)
                              .where(StrategyJob.status == 'queued', StrategyJob.kind == 'integration')
                              .order_by(StrategyJob.created_at).limit(10)).all()
    for job_id in ids:
        token = uuid.uuid4().hex
        with get_database().transaction() as session:
            changed = session.execute(update(StrategyJob)
                                      .where(StrategyJob.id == job_id,
                                             StrategyJob.status == 'queued')
                                      .values(status='running', owner_id=owner_id,
                                              token=token, heartbeat_at=func.current_timestamp(),
                                              lease_until=date_offset(func.current_timestamp(),
                                                                      config.MULTIWORKER_JOB_LEASE_SECONDS, 'SECOND'))).rowcount
        if changed == 1:
            with get_database().transaction() as session:
                row = session.get(StrategyJob, job_id)
                return row.id, row.kind, row.strategy_id, token
    return None


def is_active(orm, job_id, token):
    return bool(orm.execute_query(select(StrategyJob.id)
                                  .where(StrategyJob.id == job_id,
                                         StrategyJob.status == 'running',
                                         StrategyJob.token == token,
                                         StrategyJob.lease_until > func.current_timestamp())))


def finish(orm, job_id, token, succeeded):
    return orm.execute_update(update(StrategyJob)
                              .where(StrategyJob.id == job_id,
                                     StrategyJob.status == 'running',
                                     StrategyJob.token == token,
                                     StrategyJob.lease_until > func.current_timestamp())
                              .values(status='completed' if succeeded else 'failed',
                                      finished_at=datetime.now())) == 1


def running_jobs(owner_id):
    with get_database().transaction() as session:
        return [(row.id, row.kind, row.strategy_id, row.token)
                for row in session.scalars(select(StrategyJob).where(
                    StrategyJob.status == 'running',
                    StrategyJob.lease_until <= func.current_timestamp())).all()]


def heartbeat_owned(owner_id):
    with get_database().transaction() as session:
        return session.execute(update(StrategyJob)
                               .where(StrategyJob.status == 'running',
                                      StrategyJob.owner_id == owner_id,
                                      StrategyJob.lease_until > func.current_timestamp())
                               .values(heartbeat_at=func.current_timestamp(),
                                       lease_until=date_offset(func.current_timestamp(),
                                                               config.MULTIWORKER_JOB_LEASE_SECONDS, 'SECOND'))).rowcount


def expire(orm, job_id, token):
    return orm.execute_update(update(StrategyJob)
                              .where(StrategyJob.id == job_id,
                                     StrategyJob.status == 'running',
                                     StrategyJob.token == token,
                                     StrategyJob.lease_until <= func.current_timestamp())
                              .values(status='failed', finished_at=func.current_timestamp())) == 1

"""ORM entities for this domain; fresh-system schema."""
from sqlalchemy import BigInteger, Integer, String, Text, DateTime, Index, UniqueConstraint, func
from sqlalchemy.orm import mapped_column
from models.storage.database import Base


class SchedulerTask(Base):
    __tablename__ = 'myai_scheduler_task'
    __table_args__ = (Index('idx_scheduler_task_due', 'enabled', 'next_run_at'), Index('idx_scheduler_task_owner', 'created_by'), Base.__table_args__)
    id = mapped_column(BigInteger().with_variant(Integer(), 'sqlite'), nullable=False, primary_key=True, autoincrement=True)
    task_name = mapped_column(String(128), nullable=False)
    task_type = mapped_column(String(16), nullable=False)
    config_json = mapped_column(Text, nullable=False)
    schedule_type = mapped_column(String(16), nullable=False)
    schedule_json = mapped_column(Text, nullable=False)
    timeout_seconds = mapped_column(Integer, nullable=False, default=300)
    retry_times = mapped_column(Integer, nullable=False, default=0)
    retry_interval_seconds = mapped_column(Integer, nullable=False, default=10)
    enabled = mapped_column(Integer, nullable=False, default=1)
    last_run_at = mapped_column(DateTime, nullable=True)
    next_run_at = mapped_column(DateTime, nullable=True)
    last_run_status = mapped_column(String(20), nullable=False, default='idle')
    last_run_message = mapped_column(String(1000), nullable=False, default='')
    last_run_duration_ms = mapped_column(Integer, nullable=False, default=0)
    run_count = mapped_column(Integer, nullable=False, default=0)
    fail_count = mapped_column(Integer, nullable=False, default=0)
    created_by = mapped_column(String(64), nullable=False)
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())
    updated_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp(), onupdate=func.current_timestamp())

class SchedulerRun(Base):
    __tablename__ = 'myai_scheduler_run'
    __table_args__ = (Index('idx_scheduler_run_task', 'task_id', 'id'), Index('idx_scheduler_run_started', 'started_at'), UniqueConstraint('task_id', 'scheduled_at', name='uq_scheduler_run_trigger'), Base.__table_args__)
    id = mapped_column(BigInteger().with_variant(Integer(), 'sqlite'), nullable=False, primary_key=True, autoincrement=True)
    task_id = mapped_column(BigInteger, nullable=False)
    task_name = mapped_column(String(128), nullable=False)
    task_type = mapped_column(String(16), nullable=False)
    trigger_type = mapped_column(String(16), nullable=False, default='schedule')
    scheduled_at = mapped_column(DateTime, nullable=True)
    status = mapped_column(String(16), nullable=False, default='running')
    job_state = mapped_column(String(16), nullable=True)
    job_owner = mapped_column(String(64), nullable=True)
    job_token = mapped_column(String(32), nullable=True)
    heartbeat_at = mapped_column(DateTime, nullable=True)
    lease_until = mapped_column(DateTime, nullable=True)
    started_at = mapped_column(DateTime, nullable=False)
    finished_at = mapped_column(DateTime, nullable=True)
    duration_ms = mapped_column(Integer, nullable=False, default=0)
    message = mapped_column(String(2000), nullable=False, default='')
    detail = mapped_column(Text, nullable=True)
    triggered_by = mapped_column(String(64), nullable=False, default='')
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())


class StrategyRun(Base):
    __tablename__ = 'myai_strategy_run'
    __table_args__ = (
        Index('idx_strategy_run_strategy', 'task_type', 'strategy_id', 'id'),
        Index('idx_strategy_run_started', 'started_at'),
        Base.__table_args__,
    )
    id = mapped_column(BigInteger().with_variant(Integer(), 'sqlite'), primary_key=True, autoincrement=True)
    task_type = mapped_column(String(20), nullable=False)
    strategy_id = mapped_column(BigInteger, nullable=False)
    trigger_type = mapped_column(String(16), nullable=False)
    status = mapped_column(String(16), nullable=False)
    started_at = mapped_column(DateTime, nullable=False)
    finished_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())
    duration_ms = mapped_column(BigInteger, nullable=True)
    message = mapped_column(String(1000), nullable=False)

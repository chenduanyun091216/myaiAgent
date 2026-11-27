"""ORM entities for this domain; fresh-system schema."""
from sqlalchemy import BigInteger, Integer, String, Text, DateTime, Index, func
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import mapped_column
from models.storage.database import Base


class Workflow(Base):
    __tablename__ = 'myai_workflow'
    __table_args__ = (Index('idx_jxai_workflow_owner', 'created_by'), Index('idx_jxai_workflow_api', 'api_enabled'), Base.__table_args__)
    id = mapped_column(BigInteger().with_variant(Integer(), 'sqlite'), nullable=False, primary_key=True, autoincrement=True)
    name = mapped_column(String(120), nullable=False)
    description = mapped_column(String(500), nullable=False, default='')
    definition_json = mapped_column(Text().with_variant(LONGTEXT(), 'mysql'), nullable=False)
    enabled = mapped_column(Integer, nullable=False, default=1)
    api_enabled = mapped_column(Integer, nullable=False, default=0)
    api_name = mapped_column(String(120), nullable=False, default='')
    api_method = mapped_column(String(8), nullable=False, default='POST')
    api_description = mapped_column(String(500), nullable=False, default='')
    created_by = mapped_column(String(64), nullable=False)
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())
    updated_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp(), onupdate=func.current_timestamp())

class WorkflowRun(Base):
    __tablename__ = 'myai_workflow_run'
    __table_args__ = (Index('idx_jxai_workflow_run_workflow', 'workflow_id', 'created_at'), Index('idx_jxai_workflow_run_status', 'status'), Base.__table_args__)
    run_id = mapped_column(String(32), nullable=False, primary_key=True)
    workflow_id = mapped_column(BigInteger, nullable=False)
    status = mapped_column(String(20), nullable=False)
    input_json = mapped_column(Text().with_variant(LONGTEXT(), 'mysql'), nullable=False)
    output_json = mapped_column(Text().with_variant(LONGTEXT(), 'mysql'), nullable=True)
    error_text = mapped_column(Text, nullable=True)
    current_node = mapped_column(String(64), nullable=False, default='')
    created_by = mapped_column(String(64), nullable=False)
    worker_id = mapped_column(String(64), nullable=True)
    heartbeat_at = mapped_column(DateTime, nullable=True)
    workflow_snapshot_json = mapped_column(Text().with_variant(LONGTEXT(), 'mysql'), nullable=True)
    request_auth_json = mapped_column(Text, nullable=True)
    queued_file_bytes = mapped_column(BigInteger, nullable=False, default=0, server_default='0')
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())
    started_at = mapped_column(DateTime, nullable=True)
    finished_at = mapped_column(DateTime, nullable=True)


class WorkflowQueueGate(Base):
    __tablename__ = 'myai_workflow_queue_gate'
    id = mapped_column(Integer, primary_key=True)

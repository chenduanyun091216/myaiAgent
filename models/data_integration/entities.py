"""ORM entities for this domain; fresh-system schema."""
from sqlalchemy import BigInteger, Integer, String, Text, DateTime, Time, Index, func
from sqlalchemy.orm import mapped_column
from models.storage.database import Base


class IntegrationStrategy(Base):
    __tablename__ = 'myai_data_integration_strategy'
    __table_args__ = (Index('idx_data_integration_due', 'enabled', 'next_run_at'), Index('idx_data_integration_owner', 'created_by'), Base.__table_args__)
    id = mapped_column(BigInteger().with_variant(Integer(), 'sqlite'), nullable=False, primary_key=True, autoincrement=True)
    strategy_name = mapped_column(String(128), nullable=False)
    source_data_source_id = mapped_column(String(32), nullable=True, comment='业务数据源标识')
    source_db = mapped_column(String(10), nullable=False)
    source_table = mapped_column(String(255), nullable=False)
    target_data_source_id = mapped_column(String(32), nullable=True, comment='业务数据源标识')
    target_db = mapped_column(String(10), nullable=False)
    target_table = mapped_column(String(255), nullable=False)
    source_where = mapped_column(Text, nullable=True)
    delete_before_write = mapped_column(Integer, nullable=False, default=0)
    delete_where = mapped_column(Text, nullable=True)
    schedule_type = mapped_column(String(20), nullable=False, default='polling')
    poll_interval_minutes = mapped_column(Integer, nullable=False, default=60)
    daily_time = mapped_column(Time, nullable=True)
    month_day = mapped_column(Integer, nullable=True)
    enabled = mapped_column(Integer, nullable=False, default=1)
    last_run_at = mapped_column(DateTime, nullable=True)
    last_run_duration_ms = mapped_column(BigInteger, nullable=True)
    next_run_at = mapped_column(DateTime, nullable=True)
    last_run_status = mapped_column(String(20), nullable=False, default='idle')
    last_run_message = mapped_column(String(1000), nullable=True, default='')
    last_selected_rows = mapped_column(Integer, nullable=False, default=0)
    last_written_rows = mapped_column(Integer, nullable=False, default=0)
    last_deleted_rows = mapped_column(Integer, nullable=False, default=0)
    last_failed_rows = mapped_column(Integer, nullable=False, default=0)
    created_by = mapped_column(String(64), nullable=False)
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())
    updated_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp(), onupdate=func.current_timestamp())

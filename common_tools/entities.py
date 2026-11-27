"""ORM entities for this domain; fresh-system schema."""
from sqlalchemy import BigInteger, Integer, String, Text, DateTime, Index, func
from sqlalchemy.orm import mapped_column
from models.storage.database import Base


class SqlAudit(Base):
    __tablename__ = 'myai_common_sql_audit'
    __table_args__ = (Index('idx_jxai_common_sql_audit_user', 'username', 'created_at'), Index('idx_jxai_common_sql_audit_database', 'database_name', 'created_at'), Base.__table_args__)
    id = mapped_column(BigInteger().with_variant(Integer(), 'sqlite'), nullable=False, primary_key=True, autoincrement=True)
    username = mapped_column(String(64), nullable=False)
    database_name = mapped_column(String(16), nullable=False)
    statement_type = mapped_column(String(16), nullable=False)
    sql_text = mapped_column(Text, nullable=False)
    affected_rows = mapped_column(Integer, nullable=True)
    success = mapped_column(Integer, nullable=False, default=0)
    error_message = mapped_column(String(1000), nullable=False, default='')
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())

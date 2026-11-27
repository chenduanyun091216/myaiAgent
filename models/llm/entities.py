"""ORM entities for this domain; fresh-system schema."""
from sqlalchemy import BigInteger, Integer, String, Text, DateTime, Numeric, Index, func
from sqlalchemy.orm import mapped_column
from models.storage.database import Base


class PromptTemplate(Base):
    __tablename__ = 'myai_prompt_templates'
    __table_args__ = (Index('idx_identifier', 'identifier'), dict(Base.__table_args__, mysql_row_format='DYNAMIC'))
    id = mapped_column(BigInteger().with_variant(Integer(), 'sqlite'), nullable=False, primary_key=True, autoincrement=True)
    identifier = mapped_column(String(255), nullable=False, unique=True)
    prompt = mapped_column(Text, nullable=False)
    model = mapped_column(String(255), nullable=True)
    temperature = mapped_column(Numeric(3, 2), nullable=True, default=0.70)
    top_p = mapped_column(Numeric(3, 2), nullable=True, default=1.0)
    expected_response_format = mapped_column(String(50), nullable=True, default='text')
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())
    updated_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp(), onupdate=func.current_timestamp())
    created_by = mapped_column(String(64), nullable=False, default='__system__')
    updated_by = mapped_column(String(64), nullable=True)

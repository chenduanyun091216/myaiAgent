"""Published knowledge and per-user reactions."""

from sqlalchemy import BigInteger, Date, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.mysql import MEDIUMTEXT
from sqlalchemy.orm import mapped_column

from models.storage.database import Base


class KnowledgeItem(Base):
    __tablename__ = 'myai_knowledge_item'
    __table_args__ = (
        Index('idx_knowledge_owner', 'created_by', 'created_at'),
        Index('idx_knowledge_heat', 'heat'),
        UniqueConstraint('source_message_id', name='uk_knowledge_source_message'),
        Base.__table_args__,
    )
    id = mapped_column(String(32), primary_key=True)
    title = mapped_column(String(180), nullable=False)
    collection_name = mapped_column(String(90), nullable=False, default='jxai_knowledge_base')
    kind = mapped_column(String(16), nullable=False)
    content = mapped_column(Text().with_variant(MEDIUMTEXT(), 'mysql'), nullable=False, default='')
    ocr_images = mapped_column(Integer, nullable=False, default=0, server_default='0')
    file_id = mapped_column(String(32), nullable=True)
    source_message_id = mapped_column(BigInteger, nullable=True)
    created_by = mapped_column(String(64), nullable=False)
    status = mapped_column(String(16), nullable=False, default='queued')
    error = mapped_column(String(255), nullable=False, default='')
    heat = mapped_column(Integer, nullable=False, default=0)
    search_count = mapped_column(Integer, nullable=False, default=0)
    view_count = mapped_column(Integer, nullable=False, default=0)
    contributor_view_count = mapped_column(Integer, nullable=False, default=0)
    like_count = mapped_column(Integer, nullable=False, default=0)
    claim_id = mapped_column(String(32), nullable=True)
    claimed_at = mapped_column(DateTime, nullable=True)
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())


class KnowledgeLike(Base):
    __tablename__ = 'myai_knowledge_like'
    __table_args__ = (Index('idx_knowledge_like_user', 'username'), Base.__table_args__)
    item_id = mapped_column(String(32), ForeignKey('myai_knowledge_item.id'), primary_key=True)
    username = mapped_column(String(64), primary_key=True)
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())


class KnowledgeQuery(Base):
    __tablename__ = 'myai_knowledge_query'
    __table_args__ = dict(Base.__table_args__, mysql_row_format='DYNAMIC')
    query = mapped_column(String(500), primary_key=True)
    count = mapped_column(Integer, nullable=False, default=0)


class KnowledgeSearchDaily(Base):
    __tablename__ = 'myai_knowledge_search_daily'
    day = mapped_column(Date, primary_key=True)
    count = mapped_column(Integer, nullable=False, default=0)


class KnowledgeSearchHistory(Base):
    __tablename__ = 'myai_knowledge_search_history'
    __table_args__ = dict(Base.__table_args__, mysql_row_format='DYNAMIC')
    username = mapped_column(String(64), primary_key=True)
    query = mapped_column(String(500), primary_key=True)
    searched_at = mapped_column(DateTime, nullable=False)


class KnowledgeAttachment(Base):
    __tablename__ = 'myai_knowledge_attachment'
    item_id = mapped_column(String(32), ForeignKey('myai_knowledge_item.id'), primary_key=True)
    file_id = mapped_column(String(32), primary_key=True)
    position = mapped_column(Integer, nullable=False)

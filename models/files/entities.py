"""ORM entities for this domain; fresh-system schema."""
from sqlalchemy import BigInteger, Integer, String, Text, DateTime, Index, UniqueConstraint, func
from sqlalchemy.dialects.mysql import MEDIUMTEXT
from sqlalchemy.orm import mapped_column
from models.storage.database import Base


class StoredFile(Base):
    __tablename__ = 'myai_file'
    __table_args__ = (Index('idx_jxai_file_owner', 'created_by', 'created_at'), Index('idx_jxai_file_run', 'run_id'), Index('idx_jxai_file_hash', 'storage_key'), Index('idx_jxai_file_collection', 'collection_name'), Index('idx_jxai_file_common_download', 'created_by', 'common_download', 'created_at'), Base.__table_args__)
    file_id = mapped_column(String(32), nullable=False, primary_key=True)
    storage_key = mapped_column(String(64), nullable=False)
    original_name = mapped_column(String(255), nullable=False)
    media_type = mapped_column(String(128), nullable=False)
    size_bytes = mapped_column(BigInteger, nullable=False)
    sha256 = mapped_column(String(64), nullable=False)
    created_by = mapped_column(String(64), nullable=False)
    workflow_id = mapped_column(BigInteger, nullable=True)
    run_id = mapped_column(String(32), nullable=True)
    source = mapped_column(String(32), nullable=False, default='upload')
    collection_name = mapped_column(String(90), nullable=True)
    remark = mapped_column(String(255), nullable=False, default='')
    common_download = mapped_column(Integer, nullable=False, default=0)
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())
    expires_at = mapped_column(DateTime, nullable=True)

class FileGroup(Base):
    __tablename__ = 'myai_file_group'
    __table_args__ = (UniqueConstraint('created_by', 'name', name='uk_jxai_file_group_owner_name'), Index('idx_jxai_file_group_owner', 'created_by', 'created_at'), Base.__table_args__)
    group_id = mapped_column(String(32), nullable=False, primary_key=True)
    name = mapped_column(String(80), nullable=False)
    created_by = mapped_column(String(64), nullable=False)
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())

class FileGroupMember(Base):
    __tablename__ = 'myai_file_group_member'
    __table_args__ = (Index('idx_jxai_file_group_member_file', 'file_id'), Index('idx_jxai_file_group_member_group', 'group_id'), Base.__table_args__)
    group_id = mapped_column(String(32), nullable=False, primary_key=True)
    file_id = mapped_column(String(32), nullable=False, primary_key=True)
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())

class PersonalFavorite(Base):
    __tablename__ = 'myai_personal_favorite'
    __table_args__ = (Index('idx_personal_favorite_owner', 'username', 'created_at'), Base.__table_args__)
    id = mapped_column(String(32), nullable=False, primary_key=True)
    username = mapped_column(String(64), nullable=False)
    kind = mapped_column(String(12), nullable=False)
    title = mapped_column(String(120), nullable=False)
    content = mapped_column(Text().with_variant(MEDIUMTEXT(), 'mysql'), nullable=False)
    url = mapped_column(String(2048), nullable=False, default='')
    filename = mapped_column(String(255), nullable=False, default='')
    size_bytes = mapped_column(BigInteger, nullable=False, default=0)
    pinned = mapped_column(Integer, nullable=False, default=0, server_default='0')
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())
    updated_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp(), onupdate=func.current_timestamp())

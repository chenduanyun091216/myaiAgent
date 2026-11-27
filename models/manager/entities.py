"""ORM entities for this domain; fresh-system schema."""
from sqlalchemy import BigInteger, Integer, String, Date, DateTime, ForeignKey, Index, Text, func
from sqlalchemy.orm import mapped_column
from models.storage.database import Base


class User(Base):
    __tablename__ = 'myai_user'
    __table_args__ = (Index('idx_jxai_user_status', 'status'), Index('idx_jxai_user_admin', 'is_admin'), Base.__table_args__)
    id = mapped_column(BigInteger().with_variant(Integer(), 'sqlite'), nullable=False, primary_key=True, autoincrement=True)
    username = mapped_column(String(64), nullable=False, unique=True)
    password_hash = mapped_column(String(255), nullable=False)
    password_changed_at = mapped_column(DateTime, nullable=True)
    failed_password_attempts = mapped_column(Integer, nullable=False, server_default='0')
    login_blocked_until = mapped_column(DateTime, nullable=True)
    full_name = mapped_column(String(100), nullable=True, default='')
    organization = mapped_column(String(255), nullable=True, default='')
    application_reason = mapped_column(String(1000), nullable=True, default='')
    status = mapped_column(String(20), nullable=False, default='pending')
    is_admin = mapped_column(Integer, nullable=False, default=0)
    role_id = mapped_column(Integer, nullable=True)
    avatar_mode = mapped_column(String(12), nullable=False, default='preset')
    avatar_preset = mapped_column(String(24), nullable=False, default='portrait_01')
    avatar_file_id = mapped_column(String(32), nullable=True)
    active_session_id = mapped_column(String(32), nullable=True)
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())
    approved_at = mapped_column(DateTime, nullable=True)
    updated_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp(), onupdate=func.current_timestamp())

class UserExtend(Base):
    __tablename__ = 'myai_user_extend'
    user_id = mapped_column(BigInteger().with_variant(Integer(), 'sqlite'), ForeignKey('myai_user.id', ondelete='CASCADE'), primary_key=True, autoincrement=False)
    company = mapped_column(String(255))
    department = mapped_column(String(255))
    team = mapped_column(String(255))
    position = mapped_column(String(255))
    job_title = mapped_column(String(255))
    supervisor_id = mapped_column(BigInteger().with_variant(Integer(), 'sqlite'), ForeignKey('myai_user.id', ondelete='SET NULL'))
    work_location = mapped_column(String(255))
    hire_date = mapped_column(Date)
    gender = mapped_column(String(20))
    birth_date = mapped_column(Date)
    phone = mapped_column(String(64))
    home_address = mapped_column(String(500))
    emergency_contact = mapped_column(String(100))
    emergency_phone = mapped_column(String(64))
    birthday_enabled = mapped_column(Integer, nullable=False, server_default='0')
    updated_by = mapped_column(String(64), nullable=False)
    updated_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp(), onupdate=func.current_timestamp())


class ManagerRole(Base):
    __tablename__ = 'myai_manager_role'
    __table_args__ = (Index('idx_manager_role_kind', 'kind'), Base.__table_args__)
    id = mapped_column(Integer, primary_key=True, autoincrement=True)
    name = mapped_column(String(64), nullable=False, unique=True)
    kind = mapped_column(String(16), nullable=False, default='regular')
    menus_json = mapped_column(Text, nullable=False, default='[]')
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())

class CollectionOwner(Base):
    __tablename__ = 'myai_collection_owner'
    __table_args__ = (Index('idx_collection_owner_user', 'owner_username'), Base.__table_args__)
    collection_name = mapped_column(String(90), nullable=False, primary_key=True)
    owner_username = mapped_column(String(64), nullable=False, default='__system__')
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())


class UserActivity(Base):
    __tablename__ = 'myai_user_activity'
    __table_args__ = (Index('idx_user_activity_user_time', 'user_id', 'created_at', 'id'), Index('uq_user_activity_daily', 'user_id', 'module', 'activity_date', unique=True), Base.__table_args__)
    id = mapped_column(BigInteger().with_variant(Integer(), 'sqlite'), primary_key=True, autoincrement=True)
    user_id = mapped_column(BigInteger, nullable=False)
    username = mapped_column(String(64), nullable=False)
    event_type = mapped_column(String(16), nullable=False)
    client_ip = mapped_column(String(64), nullable=True)
    module = mapped_column(String(32), nullable=False, default='')
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())
    activity_date = mapped_column(Date, nullable=True)
    visit_count = mapped_column(BigInteger, nullable=False, server_default='1')
    last_visited_at = mapped_column(DateTime, nullable=True)

class AbaoUserProfile(Base):
    __tablename__ = 'myai_user_abao_profile'
    __table_args__ = Base.__table_args__
    username = mapped_column(String(64), nullable=False, primary_key=True)
    profile = mapped_column(Text, nullable=False, default='')
    style = mapped_column(Text, nullable=False, default='')
    updated_by = mapped_column(String(64), nullable=False, default='')
    updated_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp(), onupdate=func.current_timestamp())

class AbaoNotification(Base):
    __tablename__ = 'myai_user_abao_notification'
    username = mapped_column(String(64), nullable=False, primary_key=True)
    notification_date = mapped_column(Date, nullable=False, primary_key=True)
    kind = mapped_column(String(16), nullable=False)
    module = mapped_column(String(32), nullable=False, default='')
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())

class QuickAccess(Base):
    __tablename__ = 'myai_manager_quick_access'
    username = mapped_column(String(64), nullable=False, primary_key=True)
    items_json = mapped_column(Text, nullable=False, default='[]')
    updated_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp(), onupdate=func.current_timestamp())

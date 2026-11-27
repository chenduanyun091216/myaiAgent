"""ORM entities for this domain; fresh-system schema."""
from sqlalchemy import BigInteger, Integer, String, Text, DateTime, Index, LargeBinary, Boolean, func
from sqlalchemy.dialects.mysql import LONGBLOB, LONGTEXT
from sqlalchemy.orm import mapped_column
from models.storage.database import Base


class StudioAgent(Base):
    __tablename__ = 'myai_agent_studio'
    __table_args__ = (Index('idx_jxai_agent_studio_owner', 'created_by'), Index('idx_jxai_agent_studio_updated', 'updated_at'), Index('idx_jxai_agent_studio_api', 'api_enabled'), Base.__table_args__)
    id = mapped_column(BigInteger().with_variant(Integer(), 'sqlite'), nullable=False, primary_key=True, autoincrement=True)
    name = mapped_column(String(120), nullable=False)
    description = mapped_column(String(500), nullable=False, default='')
    instructions = mapped_column(Text().with_variant(LONGTEXT(), 'mysql'), nullable=False)
    model = mapped_column(String(255), nullable=False, default='')
    agent_type = mapped_column(String(20), nullable=False, default='dialogue', server_default='dialogue')
    runtime_engine = mapped_column(String(20), nullable=False, default='agent', server_default='agent')
    scenario_active_model_id = mapped_column(String(32), nullable=True)
    project_name = mapped_column(String(255), nullable=False, default='', server_default='')
    local_project_bound = mapped_column(Boolean, nullable=False, default=False, server_default='0')
    tools_json = mapped_column(Text().with_variant(LONGTEXT(), 'mysql'), nullable=False)
    collections_json = mapped_column(Text().with_variant(LONGTEXT(), 'mysql'), nullable=False)
    api_enabled = mapped_column(Integer, nullable=False, default=0)
    api_name = mapped_column(String(120), nullable=False, default='')
    api_description = mapped_column(String(500), nullable=False, default='')
    is_pinned = mapped_column(Boolean, nullable=False, default=False, server_default='0')
    created_by = mapped_column(String(64), nullable=False)
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())
    updated_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp(), onupdate=func.current_timestamp())

class StudioRun(Base):
    __tablename__ = 'myai_agent_studio_run'
    __table_args__ = (Index('idx_jxai_agent_studio_run_agent', 'agent_id', 'created_at'), Index('idx_jxai_agent_studio_run_owner', 'created_by', 'created_at'), Base.__table_args__)
    run_id = mapped_column(String(32), nullable=False, primary_key=True)
    agent_id = mapped_column(BigInteger, nullable=False)
    created_by = mapped_column(String(64), nullable=False)
    status = mapped_column(String(20), nullable=False)
    duration_ms = mapped_column(Integer, nullable=False, default=0)
    tool_count = mapped_column(Integer, nullable=False, default=0)
    error_type = mapped_column(String(120), nullable=False, default='')
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())


class StudioCustomTool(Base):
    __tablename__ = 'myai_agent_studio_custom_tool'
    __table_args__ = (Index('idx_jxai_studio_custom_tool_owner', 'created_by'), Base.__table_args__)
    id = mapped_column(String(39), nullable=False, primary_key=True)
    created_by = mapped_column(String(64), nullable=False)
    definition_json = mapped_column(Text().with_variant(LONGTEXT(), 'mysql'), nullable=False)


class StudioConversation(Base):
    __tablename__ = 'myai_agent_studio_conversation'
    __table_args__ = (
        Index('idx_jxai_agent_studio_conversation_owner', 'agent_id', 'created_by', 'updated_at'),
        Base.__table_args__,
    )
    id = mapped_column(String(32), nullable=False, primary_key=True)
    agent_id = mapped_column(BigInteger, nullable=False)
    created_by = mapped_column(String(64), nullable=False)
    title = mapped_column(String(160), nullable=False, default='新对话')
    is_pinned = mapped_column(Boolean, nullable=False, default=False, server_default='0')
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())
    updated_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp(), onupdate=func.current_timestamp())


class StudioMessage(Base):
    __tablename__ = 'myai_agent_studio_message'
    __table_args__ = (
        Index('idx_jxai_agent_studio_message_conversation', 'conversation_id', 'id'),
        Base.__table_args__,
    )
    id = mapped_column(BigInteger().with_variant(Integer(), 'sqlite'), nullable=False, primary_key=True, autoincrement=True)
    conversation_id = mapped_column(String(32), nullable=False)
    role = mapped_column(String(20), nullable=False)
    content = mapped_column(Text().with_variant(LONGTEXT(), 'mysql'), nullable=False)
    trace_json = mapped_column(Text().with_variant(LONGTEXT(), 'mysql'), nullable=False, default='[]')
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())


class StudioWorkspaceFile(Base):
    __tablename__ = 'myai_agent_studio_workspace_file'
    __table_args__ = dict(Base.__table_args__, mysql_row_format='DYNAMIC')
    agent_id = mapped_column(BigInteger, nullable=False, primary_key=True)
    relative_path = mapped_column(String(512), nullable=False, primary_key=True)
    base_content = mapped_column(LargeBinary().with_variant(LONGBLOB(), 'mysql'), nullable=True)
    content = mapped_column(LargeBinary().with_variant(LONGBLOB(), 'mysql'), nullable=False)
    base_sha256 = mapped_column(String(64), nullable=False, default='')
    content_sha256 = mapped_column(String(64), nullable=False)
    updated_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp(), onupdate=func.current_timestamp())

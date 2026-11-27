"""ORM entities for this domain; fresh-system schema."""
from sqlalchemy import BigInteger, Integer, String, Text, Date, DateTime, ForeignKey, Index, UniqueConstraint, func
from sqlalchemy.orm import mapped_column
from models.storage.database import Base


class ChatFormerUser(Base):
    __tablename__ = 'myai_wichat_former_user'
    identity = mapped_column(String(64), primary_key=True)
    username = mapped_column(String(64), nullable=False, index=True)


class ChatConversation(Base):
    __tablename__ = 'myai_wichat_conversation'
    __table_args__ = (Index('idx_wichat_recent', 'last_message_at'), Base.__table_args__)
    id = mapped_column(String(32), nullable=False, primary_key=True)
    kind = mapped_column(String(12), nullable=False)
    title = mapped_column(String(120), nullable=False, default='')
    direct_key = mapped_column(String(129), nullable=True, unique=True)
    created_by = mapped_column(String(64), nullable=False)
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())
    last_message_at = mapped_column(DateTime, nullable=True)
    dissolved_at = mapped_column(DateTime, nullable=True)

class ChatMember(Base):
    __tablename__ = 'myai_wichat_member'
    __table_args__ = (Index('idx_wichat_user', 'username', 'conversation_id'), Base.__table_args__)
    conversation_id = mapped_column(String(32), nullable=False, primary_key=True)
    username = mapped_column(String(64), nullable=False, primary_key=True)
    joined_after = mapped_column(BigInteger, nullable=False, default=0)
    last_read = mapped_column(BigInteger, nullable=False, default=0)
    inbox_chat_read = mapped_column(BigInteger, nullable=False, server_default='0')
    inbox_alert_read = mapped_column(BigInteger, nullable=False, server_default='0')
    conversation_remark = mapped_column(String(120), nullable=False, default='')
    joined_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())
    is_pinned = mapped_column(Integer, nullable=False, default=0)
    is_hidden = mapped_column(Integer, nullable=False, default=0)
    sort_order = mapped_column(Integer, nullable=False, default=0)

class ChatMessage(Base):
    __tablename__ = 'myai_wichat_message'
    __table_args__ = (UniqueConstraint('sender', 'conversation_id', 'client_id', name='uk_wichat_message_client_scope'), Index('idx_wichat_messages', 'conversation_id', 'id'), Base.__table_args__)
    id = mapped_column(BigInteger().with_variant(Integer(), 'sqlite'), nullable=False, primary_key=True, autoincrement=True)
    conversation_id = mapped_column(String(32), nullable=False)
    sender = mapped_column(String(64), nullable=False)
    client_id = mapped_column(String(64), nullable=False)
    body = mapped_column(Text, nullable=False)
    attachment_id = mapped_column(String(32), nullable=True)
    forward_meta = mapped_column(Text, nullable=True)
    reply_meta = mapped_column(Text, nullable=True)
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())
    kind = mapped_column(String(12), nullable=False, default='normal')
    llm_answer = mapped_column(Text, nullable=True)

    recalled_at = mapped_column(DateTime, nullable=True)
    generation_token = mapped_column(String(32), nullable=True)
    generation_until = mapped_column(DateTime, nullable=True)


class ChatMessageRecall(Base):
    __tablename__ = 'myai_wichat_message_recall'
    message_id = mapped_column(BigInteger, primary_key=True)
    conversation_id = mapped_column(String(32), nullable=False)
    sender = mapped_column(String(64), nullable=False)
    actor = mapped_column(String(64), nullable=False)
    recalled_at = mapped_column(DateTime, nullable=False)


class ChatFavorite(Base):
    __tablename__ = 'myai_wichat_favorite'
    username = mapped_column(String(64), nullable=False, primary_key=True)
    message_id = mapped_column(BigInteger, nullable=False, primary_key=True)
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())

class ChatHidden(Base):
    __tablename__ = 'myai_wichat_hidden'
    username = mapped_column(String(64), nullable=False, primary_key=True)
    message_id = mapped_column(BigInteger, nullable=False, primary_key=True)

class ChatAttachment(Base):
    __tablename__ = 'myai_wichat_attachment'
    __table_args__ = (Index('idx_wichat_file', 'file_id'), Base.__table_args__)
    conversation_id = mapped_column(String(32), nullable=False, primary_key=True)
    message_id = mapped_column(BigInteger, nullable=False, primary_key=True)
    file_id = mapped_column(String(32), nullable=False, primary_key=True)
    original_name = mapped_column(String(255), nullable=False, default='')
    media_type = mapped_column(String(128), nullable=False, default='')
    size_bytes = mapped_column(BigInteger, nullable=False, default=0)
    expired_at = mapped_column(DateTime, nullable=True)


class ChatSyncClock(Base):
    __tablename__ = 'myai_wichat_sync_clock'
    id = mapped_column(Integer, primary_key=True)
    revision = mapped_column(BigInteger, nullable=False, default=0)
    floor = mapped_column(BigInteger, nullable=False, default=0)


class ChatSyncEvent(Base):
    __tablename__ = 'myai_wichat_sync_event'
    __table_args__ = (Index('idx_wichat_sync_user', 'username', 'revision'), Index('idx_wichat_sync_created', 'created_at'), Base.__table_args__)
    revision = mapped_column(BigInteger, primary_key=True)
    username = mapped_column(String(64), primary_key=True)
    kind = mapped_column(String(32), nullable=False)
    conversation_id = mapped_column(String(32), nullable=False, default='')
    message_ids = mapped_column(Text, nullable=False, default='[]')
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())


class AbaoMemory(Base):
    __tablename__ = 'myai_user_abao_memory'
    __table_args__ = (Index('idx_abao_memory_owner_status', 'username', 'status', 'updated_at'), Base.__table_args__)
    id = mapped_column(String(32), primary_key=True)
    username = mapped_column(String(64), nullable=False)
    category = mapped_column(String(24), nullable=False, default='work')
    content = mapped_column(Text, nullable=False)
    status = mapped_column(String(16), nullable=False, default='active')
    source_type = mapped_column(String(24), nullable=False, default='manual')
    source_id = mapped_column(String(128), nullable=False, default='')
    source_excerpt = mapped_column(Text, nullable=False, default='')
    file_id = mapped_column(String(32), nullable=True)
    file_name = mapped_column(String(255), nullable=False, default='')
    version = mapped_column(Integer, nullable=False, default=1, server_default='1')
    confidence = mapped_column(Integer, nullable=False, default=100)
    expires_at = mapped_column(DateTime, nullable=True)
    supersedes_id = mapped_column(String(32), nullable=True)
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())
    updated_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp(), onupdate=func.current_timestamp())


class AbaoMemoryDigest(Base):
    __tablename__ = 'myai_user_abao_memory_digest'
    username = mapped_column(String(64), primary_key=True)
    category = mapped_column(String(24), primary_key=True)
    fingerprint = mapped_column(String(64), nullable=False, comment="来源版本指纹")
    topics_json = mapped_column(Text, nullable=False, comment="主题摘要与来源版本")
    checked_day = mapped_column(String(10), nullable=False, comment="最近检查日期")


class AbaoPreference(Base):
    __tablename__ = 'myai_user_abao_preference'
    username = mapped_column(String(64), primary_key=True)
    source_settings_json = mapped_column(Text, nullable=False, default='{}')
    reminders_enabled = mapped_column(Integer, nullable=False, default=1)
    task_alerts_enabled = mapped_column(Integer, nullable=False, default=1, server_default='1')
    quiet_start = mapped_column(String(5), nullable=False, default='22:00')
    quiet_end = mapped_column(String(5), nullable=False, default='08:00')
    proactive_daily_limit = mapped_column(Integer, nullable=False, default=2, server_default='2')
    topic_gap_days = mapped_column(Integer, nullable=False, default=3, server_default='3')
    max_follow_ups = mapped_column(Integer, nullable=False, default=2, server_default='2')
    updated_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp(), onupdate=func.current_timestamp())


class AbaoCandidate(Base):
    __tablename__ = 'myai_user_abao_candidate'
    __table_args__ = (Index('idx_abao_candidate_owner_status', 'username', 'status', 'created_at'), Base.__table_args__)
    id = mapped_column(String(32), primary_key=True)
    username = mapped_column(String(64), nullable=False)
    category = mapped_column(String(24), nullable=False, default='work')
    content = mapped_column(Text, nullable=False)
    source_type = mapped_column(String(24), nullable=False, default='manual')
    source_id = mapped_column(String(128), nullable=False, default='')
    source_excerpt = mapped_column(Text, nullable=False, default='')
    file_id = mapped_column(String(32), nullable=True)
    file_name = mapped_column(String(255), nullable=False, default='')
    status = mapped_column(String(16), nullable=False, default='pending')
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())


class AbaoFollowUp(Base):
    __tablename__ = 'myai_user_abao_follow_up'
    __table_args__ = (Index('idx_abao_follow_up_due', 'status', 'next_at'), Base.__table_args__)
    id = mapped_column(String(32), primary_key=True)
    username = mapped_column(String(64), nullable=False)
    topic = mapped_column(String(500), nullable=False)
    kind = mapped_column(String(16), nullable=False, default='resolution', server_default='resolution')
    source_type = mapped_column(String(24), nullable=False, default='manual')
    source_id = mapped_column(String(128), nullable=False, default='')
    status = mapped_column(String(16), nullable=False, default='pending')
    next_at = mapped_column(DateTime, nullable=True)
    follow_count = mapped_column(Integer, nullable=False, default=0)
    claimed_until = mapped_column(DateTime, nullable=True)
    last_sent_at = mapped_column(DateTime, nullable=True)
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())


class AbaoOutbox(Base):
    __tablename__ = 'myai_user_abao_outbox'
    __table_args__ = (UniqueConstraint('event_key', name='uk_abao_outbox_event'), Index('idx_abao_outbox_status', 'status', 'created_at'), Base.__table_args__)
    id = mapped_column(String(32), primary_key=True)
    event_key = mapped_column(String(191), nullable=False)
    username = mapped_column(String(64), nullable=False)
    event_type = mapped_column(String(24), nullable=False)
    payload_json = mapped_column(Text, nullable=False)
    status = mapped_column(String(16), nullable=False, default='pending')
    attempts = mapped_column(Integer, nullable=False, default=0)
    claimed_until = mapped_column(DateTime, nullable=True)
    created_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())
    delivered_at = mapped_column(DateTime, nullable=True)


class AbaoAnnouncement(Base):
    __tablename__ = 'myai_abao_announcement'
    __table_args__ = (Index('idx_abao_announcement_published', 'published_at', 'id'), Base.__table_args__)
    id = mapped_column(String(32), primary_key=True)
    version = mapped_column(String(80), nullable=False, unique=True)
    title = mapped_column(String(200), nullable=False)
    summary = mapped_column(Text, nullable=False)
    detail_path = mapped_column(String(500), nullable=True)
    audience = mapped_column(String(80), nullable=False)
    rich_body = mapped_column(Text, nullable=True)
    published_by = mapped_column(String(64), nullable=True)
    published_at = mapped_column(DateTime, nullable=False)
    expires_at = mapped_column(DateTime, nullable=True)
    withdrawn_at = mapped_column(DateTime, nullable=True)


class AbaoAnnouncementRead(Base):
    __tablename__ = 'myai_abao_announcement_read'
    user_id = mapped_column(String(64), primary_key=True)
    announcement_id = mapped_column(String(32), primary_key=True)


class AbaoAnnouncementAudience(Base):
    __tablename__ = 'myai_abao_announcement_audience'
    announcement_id = mapped_column(String(32), primary_key=True)
    role_id = mapped_column(Integer, primary_key=True)
    role_name = mapped_column(String(64), nullable=False)


class AbaoGroupSettings(Base):
    __tablename__ = 'myai_abao_group_settings'
    conversation_id = mapped_column(String(32), primary_key=True)
    auto_answer = mapped_column(Integer, nullable=False, server_default='0')
    answer_enabled_at = mapped_column(DateTime)
    offwork_reminder = mapped_column(Integer, nullable=False, server_default='0')
    offwork_game = mapped_column(Integer, nullable=False, server_default='0')
    game_leaderboard = mapped_column(Integer, nullable=False, server_default='0')
    work_break = mapped_column(Integer, nullable=False, server_default='0')
    quiet_start = mapped_column(String(5))
    quiet_end = mapped_column(String(5))
    updated_by = mapped_column(String(64), nullable=False)
    updated_at = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp(), onupdate=func.current_timestamp())


class AbaoGroupDaily(Base):
    __tablename__ = 'myai_abao_group_daily'
    conversation_id = mapped_column(String(32), primary_key=True)
    business_date = mapped_column(Date, primary_key=True)
    reminder_sent = mapped_column(Integer, nullable=False, server_default='0')
    reminder_game = mapped_column(String(16))
    reminder_planned_at = mapped_column(DateTime)
    reminder_status = mapped_column(String(16))
    reminder_attempts = mapped_column(Integer, nullable=False, server_default='0')
    reminder_claimed_until = mapped_column(DateTime)
    reminder_claim_token = mapped_column(String(32))
    reminder_rules_version = mapped_column(Integer)
    break_content = mapped_column(String(40))


class AbaoGameRun(Base):
    __tablename__ = 'myai_abao_game_run'
    __table_args__ = (Index('idx_abao_game_leaderboard', 'conversation_id', 'rules_version', 'completed_at'), Base.__table_args__)
    id = mapped_column(String(32), primary_key=True)
    user_id = mapped_column(BigInteger().with_variant(Integer(), "sqlite"), ForeignKey("myai_user.id", ondelete="CASCADE"), nullable=False)
    conversation_id = mapped_column(String(32), nullable=False)
    game_key = mapped_column(String(16), nullable=False, server_default='snake')
    seed = mapped_column(BigInteger, nullable=False)
    rules_version = mapped_column(Integer, nullable=False)
    score = mapped_column(Integer)
    created_at = mapped_column(DateTime, nullable=False)
    expires_at = mapped_column(DateTime, nullable=False)
    completed_at = mapped_column(DateTime)


class AbaoGroupAnswer(Base):
    __tablename__ = 'myai_abao_group_answer'
    __table_args__ = (Index('idx_abao_group_answer_group', 'conversation_id', 'claimed_until'), Base.__table_args__)
    source_message_id = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    conversation_id = mapped_column(String(32), nullable=False)
    status = mapped_column(String(16), nullable=False)
    claimed_until = mapped_column(DateTime, nullable=True)
    attempts = mapped_column(Integer, nullable=False, default=0)
    delivered_at = mapped_column(DateTime, nullable=True)

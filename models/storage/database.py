"""Shared ORM engine; each operation owns its transaction and Session."""

import os
import threading
import hashlib
from weakref import WeakKeyDictionary
import asyncio
import logging
from functools import wraps
from contextlib import asynccontextmanager, contextmanager

from sqlalchemy import String, create_engine, func, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.ext.asyncio import create_async_engine
from utils.async_boundary import await_complete

from client.mysql_client import MYSQL_CHARSET
from config import config

logger = logging.getLogger(__name__)


def _io_deadline(method):
    @wraps(method)
    async def bounded(session, *args, **kwargs):
        async with asyncio.timeout(session.info['jxai_io_timeout']):
            return await method(session, *args, **kwargs)
    return bounded


class _TimedAsyncSession(AsyncSession):
    # aiomysql has no socket read/write timeout. Bound each awaited SQL/commit
    # operation, including ORM flushes and the small run_sync SQL adapters.
    execute = _io_deadline(AsyncSession.execute)
    scalar = _io_deadline(AsyncSession.scalar)
    scalars = _io_deadline(AsyncSession.scalars)
    get = _io_deadline(AsyncSession.get)
    flush = _io_deadline(AsyncSession.flush)
    run_sync = _io_deadline(AsyncSession.run_sync)
    commit = _io_deadline(AsyncSession.commit)
    rollback = _io_deadline(AsyncSession.rollback)
    close = _io_deadline(AsyncSession.close)
    invalidate = _io_deadline(AsyncSession.invalidate)


class Base(DeclarativeBase):
    __table_args__ = {'mysql_engine': 'InnoDB', 'mysql_charset': MYSQL_CHARSET}


def _register_system_entities():
    """Register all application-owned ORM tables before schema work."""
    from models.manager.settings import RuntimeSetting
    from models.manager.connection_entities import ModelConnection, DataSource
    from models.chat.repository import ChatSession, ChatMessage, UserSession
    from models.chat.embed_repository import EmbedChatSession, EmbedChatMessage
    from models.llm.usage_repository import UsageEvent, UsageDaily
    from models.manager.entities import User, CollectionOwner, QuickAccess, UserActivity, ManagerRole, AbaoUserProfile, AbaoNotification
    from models.files.entities import StoredFile, FileGroup, FileGroupMember, PersonalFavorite
    from models.wichat.entities import ChatConversation, ChatFormerUser, ChatMember, ChatMessage as WiChatMessage, ChatFavorite, ChatHidden, ChatAttachment, ChatSyncClock, ChatSyncEvent, AbaoMemory, AbaoPreference, AbaoCandidate, AbaoFollowUp, AbaoOutbox
    from models.llm.entities import PromptTemplate
    from models.workflow.entities import Workflow, WorkflowRun, WorkflowQueueGate
    from models.scheduler.entities import SchedulerTask, SchedulerRun, StrategyRun
    from models.scheduler.strategy_queue import StrategyJob
    from models.data_integration.entities import IntegrationStrategy
    from models.agent_studio.entities import StudioAgent, StudioRun, StudioConversation, StudioMessage, StudioWorkspaceFile, StudioCustomTool
    from models.agent_studio.scenario import SCENARIO_TABLES
    from models.vector.entities import VectorDocument
    from models.vector.import_queue import VectorImportTask
    from models.vector.version import VectorCollectionVersion
    from models.rag.publication import KnowledgeCleanup, KnowledgeParent, KnowledgePublication
    from models.rag.vector_sources import VectorSource
    from models.database_workbench.ai_sql_queue import AiSqlBuildTask
    from models.vector.knowledge import KnowledgePayload
    from models.knowledge_base.entities import KnowledgeItem, KnowledgeLike, KnowledgeQuery, KnowledgeSearchDaily, KnowledgeAttachment, KnowledgeSearchHistory
    from common_tools.entities import SqlAudit


_schema_thread_locks = WeakKeyDictionary()
_schema_thread_locks_guard = threading.Lock()
_schema_local = threading.local()


@contextmanager
def schema_initialization_lock(engine, *, allow_initialize=False):
    if engine.dialect.name != 'mysql':
        yield None
        return
    active = getattr(_schema_local, 'active', None)
    if active is not None and engine in active:
        yield active[engine]
        return
    if active is None:
        active = _schema_local.active = {}
    with _schema_thread_locks_guard:
        thread_lock = _schema_thread_locks.setdefault(engine, threading.RLock())
    with thread_lock:
        from models.storage.ownership import validate_schema

        database_name = engine.url.database or ''
        lock_name = 'myai_schema_' + hashlib.sha256(database_name.encode()).hexdigest()[:48]
        with engine.connect() as lock_connection:
            acquired = lock_connection.scalar(select(func.get_lock(lock_name, 120)))
            if acquired != 1:
                raise RuntimeError('等待数据库结构初始化锁超时')
            try:
                version = validate_schema(engine, lock_connection, allow_initialize=allow_initialize)
                active[engine] = (lock_connection, version)
                yield active[engine]
            finally:
                active.pop(engine, None)
                lock_connection.scalar(select(func.release_lock(lock_name)))


def identifier_type(length):
    # Business identifiers are case-sensitive.
    from sqlalchemy.dialects.mysql import VARCHAR
    return String(length).with_variant(VARCHAR(length, collation='utf8mb4_bin'), 'mysql')


def insert_missing(session, model, values):
    """Create a lockable row without overwriting an existing record."""
    if session.bind.dialect.name == 'mysql':
        from sqlalchemy.dialects.mysql import insert
        statement = insert(model).values(**values)
        column = next(iter(model.__table__.primary_key.columns))
        statement = statement.on_duplicate_key_update({column.name: column})
    else:
        from sqlalchemy.dialects.sqlite import insert
        statement = insert(model).values(**values).on_conflict_do_nothing()
    session.execute(statement)


class BusinessDatabase:
    def __init__(self, engine):
        self.engine = engine
        self.sessions = sessionmaker(engine, expire_on_commit=False)

    def init_tables(self):
        _register_system_entities()
        with schema_initialization_lock(self.engine):
            self._create_tables_and_repair_schema()

    def ensure_system_table_comments(self):
        """Register models and fill blank comments without creating or altering columns."""
        _register_system_entities()
        from models.storage.schema_comments import apply_system_comments, synchronize_system_comments

        apply_system_comments(Base.metadata)
        with schema_initialization_lock(self.engine):
            return synchronize_system_comments(self.engine, Base.metadata)

    def _create_tables_and_repair_schema(self):
        from models.storage.schema_comments import apply_system_comments, synchronize_system_comments

        apply_system_comments(Base.metadata)
        Base.metadata.create_all(self.engine)
        from models.storage.schema_columns import ensure_missing_columns
        ensure_missing_columns(self.engine, Base.metadata)
        from models.storage.schema import ensure_runtime_revision
        ensure_runtime_revision(self.engine)
        from models.storage.schema import ensure_vector_document_primary_key
        ensure_vector_document_primary_key(self.engine)
        from models.storage.schema import ensure_template_updated_by
        ensure_template_updated_by(self.engine)
        synchronize_system_comments(self.engine, Base.metadata)

    @contextmanager
    def transaction(self):
        with self.sessions.begin() as session:
            yield session


class AsyncBusinessDatabase:
    """One process/loop owns the engine; one task owns each explicit Session."""
    def __init__(self, engine):
        self.engine = engine
        self.sessions = async_sessionmaker(engine, class_=_TimedAsyncSession, expire_on_commit=False,
                                          info={'jxai_io_timeout': int(os.getenv('MYAI_MYSQL_IO_TIMEOUT', '60'))})
        self._loop = asyncio.get_running_loop()
        self._pid = os.getpid()
        self._closed = False

    def check_owner(self):
        if self._pid != os.getpid() or self._loop is not asyncio.get_running_loop():
            raise RuntimeError('Async database belongs to another process or event loop')
        if self._closed:
            raise RuntimeError('Async database is closed')

    def check_session(self, session):
        self.check_owner()
        if session.info.get('jxai_database') is not self:
            raise RuntimeError('Session belongs to another database')
        if session.info.get('jxai_task') is not asyncio.current_task():
            raise RuntimeError('Session belongs to another task')
        if not session.in_transaction():
            raise RuntimeError('Session transaction is no longer active')

    @asynccontextmanager
    async def transaction(self):
        self.check_owner()
        session = self.sessions()
        failed = False
        try:
            await session.begin()
            session.info.update(jxai_database=self, jxai_task=asyncio.current_task())
            yield session
            # Explicit commit passes through the same I/O deadline as queries.
            # A failed/uncertain commit is propagated, never replayed.
            await session.commit()
        except BaseException:
            failed = True
            try:
                await await_complete(session.rollback())
            except Exception as exc:
                logger.warning('Async transaction rollback failed: %s', type(exc).__name__)
                try:
                    await await_complete(session.invalidate())
                except Exception as invalidation_error:
                    logger.warning('Async Session invalidation failed: %s', type(invalidation_error).__name__)
            raise
        finally:
            try:
                await await_complete(session.close())
            except Exception as exc:
                try:
                    await await_complete(session.invalidate())
                except Exception as invalidation_error:
                    logger.warning('Async Session invalidation failed: %s', type(invalidation_error).__name__)
                if not failed:
                    raise
                logger.warning('Async Session cleanup failed: %s', type(exc).__name__)

    async def aclose(self):
        if not self._closed:
            self.check_owner()
            await self.engine.dispose()
            self._closed = True


_database = None
_lock = threading.Lock()


def get_database():
    global _database
    if _database is None:
        with _lock:
            if _database is None:
                url = URL.create('mysql+pymysql', username=config.MYSQL_USER,
                                 password=config.MYSQL_PASSWORD, host=config.MYSQL_HOST,
                                 port=config.MYSQL_PORT, database=config.MYSQL_DATABASE,
                                 query={'charset': MYSQL_CHARSET})
                engine = create_engine(url, pool_size=2, max_overflow=0, pool_timeout=5,
                                       pool_pre_ping=True, pool_recycle=1800,
                                       connect_args={'connect_timeout': 5,
                                                     'read_timeout': int(os.getenv('MYAI_MYSQL_IO_TIMEOUT', '60')),
                                                     'write_timeout': int(os.getenv('MYAI_MYSQL_IO_TIMEOUT', '60'))}, hide_parameters=True)
                database = BusinessDatabase(engine)
                _database = database
    return _database


def get_async_database():
    from client.async_resources import current_resources

    resources = current_resources()
    if resources is None:
        raise RuntimeError('Async database requires an application/execution resource scope')
    resources.check_owner()
    if resources.kind != 'web':
        raise RuntimeError('Background compatibility scope does not own a Web database pool')
    if resources.database is None:
        url = URL.create('mysql+aiomysql', username=config.MYSQL_USER,
                         password=config.MYSQL_PASSWORD, host=config.MYSQL_HOST,
                         port=config.MYSQL_PORT, database=config.MYSQL_DATABASE,
                         query={'charset': MYSQL_CHARSET})
        engine = create_async_engine(url, pool_size=2, max_overflow=0, pool_timeout=5,
                                     pool_pre_ping=True, pool_recycle=1800,
                                     connect_args={'connect_timeout': 5}, hide_parameters=True)
        resources.database = AsyncBusinessDatabase(engine)
    return resources.database

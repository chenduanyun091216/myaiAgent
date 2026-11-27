"""Guarded migration for the empty pre-release embedded-chat tables."""

from sqlalchemy import inspect, text


_LEGACY_SESSION_COLUMNS = {'id', 'app_id', 'subject', 'title', 'updated_at'}
_LEGACY_MESSAGE_COLUMNS = {'id', 'session_id', 'role', 'content'}


def _legacy_empty_table(engine, name, columns):
    inspector = inspect(engine)
    if not inspector.has_table(name):
        return False
    actual = {column['name'] for column in inspector.get_columns(name)}
    if actual != columns:
        return False
    primary_key = inspector.get_pk_constraint(name).get('constrained_columns') or []
    if primary_key != ['id']:
        raise RuntimeError(f'{name} 旧结构主键异常，请先检查数据库迁移')
    with engine.connect() as connection:
        if connection.execute(text(f'SELECT 1 FROM `{name}` LIMIT 1')).first():
            raise RuntimeError(f'{name} 旧结构包含历史数据，请先显式迁移后再启动')
    return True


def migrate_empty_legacy_embed_tables(engine):
    """Rename/drop columns only for the exact known legacy shape after proving it is empty."""
    if engine.dialect.name != 'mysql':
        return
    legacy_session = _legacy_empty_table(engine, 'myai_chat_embed_session', _LEGACY_SESSION_COLUMNS)
    legacy_message = _legacy_empty_table(engine, 'myai_chat_embed_message', _LEGACY_MESSAGE_COLUMNS)
    inspector = inspect(engine)
    if legacy_session and inspector.has_table('myai_chat_embed_message'):
        references_old_key = [
            foreign_key for foreign_key in inspector.get_foreign_keys('myai_chat_embed_message')
            if foreign_key.get('referred_table') == 'myai_chat_embed_session'
            and foreign_key.get('referred_columns') == ['id']
        ]
        if references_old_key and not legacy_message:
            raise RuntimeError('myai_chat_embed_message 外键仍引用旧会话主键，请先显式迁移')
        if legacy_message:
            preparer = engine.dialect.identifier_preparer
            with engine.begin() as connection:
                for foreign_key in references_old_key:
                    name = foreign_key.get('name')
                    if not name:
                        raise RuntimeError('旧消息表外键缺少名称，请先显式迁移')
                    connection.exec_driver_sql(
                        'ALTER TABLE `myai_chat_embed_message` DROP FOREIGN KEY '
                        + preparer.quote(name)
                    )
    if legacy_session:
        indexes = {index['name'] for index in inspect(engine).get_indexes('myai_chat_embed_session')}
        clauses = []
        if 'ix_chat_embed_owner' in indexes:
            clauses.append('DROP INDEX `ix_chat_embed_owner`')
        clauses.append(
            'CHANGE COLUMN `id` `session_id` '
            'VARCHAR(191) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL'
        )
        with engine.begin() as connection:
            connection.exec_driver_sql('ALTER TABLE `myai_chat_embed_session` ' + ', '.join(clauses))
    if legacy_message:
        indexes = {index['name'] for index in inspect(engine).get_indexes('myai_chat_embed_message')}
        clauses = []
        if 'ix_chat_embed_messages' in indexes:
            clauses.append('DROP INDEX `ix_chat_embed_messages`')
        clauses.extend((
            'MODIFY COLUMN `session_id` VARCHAR(191) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL',
            'DROP COLUMN `role`',
            'DROP COLUMN `content`',
        ))
        with engine.begin() as connection:
            connection.exec_driver_sql('ALTER TABLE `myai_chat_embed_message` ' + ', '.join(clauses))


def ensure_embed_indexes(engine):
    from models.chat.embed_repository import EmbedChatMessage, EmbedChatSession

    for table in (EmbedChatSession.__table__, EmbedChatMessage.__table__):
        for index in table.indexes:
            index.create(engine, checkfirst=True)

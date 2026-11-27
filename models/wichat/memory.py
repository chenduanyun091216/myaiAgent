"""User-owned persistent memories and Abao notification primitives."""

import json
import logging
import re
import threading
import time
import uuid
from datetime import datetime, timedelta

from sqlalchemy import and_, or_, select, update, func

from models.storage.database import get_database
from models.wichat.entities import AbaoMemory, AbaoPreference, AbaoCandidate, AbaoFollowUp, AbaoOutbox
from models.wichat.entities import ChatConversation, ChatMessage as WiChatMessage
from models.chat.repository import ChatMessage as SessionMessage, UserSession
from models.knowledge_base.entities import KnowledgeSearchHistory
from models.wichat.follow_up_time import beijing_time, parse_remind_at, suggested_time

logger = logging.getLogger(__name__)

_CATEGORIES = {'preference', 'profile', 'work', 'project', 'reference'}
_SOURCES = {'manual', 'abao', 'chat', 'wichat', 'knowledge', 'activity', 'workflow', 'scheduler'}
_SECRET = re.compile(r'(?i)(password|passwd|token|secret|api[_-]?key)\s*[:=]\s*\S+')
_DEFAULT_SOURCES = {
    'abao': True, 'activity': True, 'chat': True, 'wichat': True,
    'knowledge': True, 'workflow': True, 'scheduler': True,
}
_MEMORY_STOPWORDS = {'根据', '由于', '怎么', '如何', '什么', '这个', '那个', '这周', '下周', '现在', '帮我', '请帮', '我想', '一下', '相关'}
_FOLLOW_UP_ACTIONS = {
    '已解决': ('resolved', 0), '解决了': ('resolved', 0), '完成了': ('resolved', 0), '好了': ('resolved', 0),
    '不要再提醒': ('dismissed', 0), '不再提醒': ('dismissed', 0), '别再问': ('dismissed', 0), '停止跟进': ('dismissed', 0),
    '稍后提醒': ('scheduled', 1), '晚点提醒': ('scheduled', 1), '下周再问': ('scheduled', 7),
    '暂停提醒': ('paused', 0),
}


def follow_up_action(text):
    return _FOLLOW_UP_ACTIONS.get(str(text or '').strip().rstrip('。！!'))


class AbaoMemoryConflictError(ValueError):
    pass


def _notification_payload_json(payload):
    if not isinstance(payload, dict):
        raise ValueError('A宝通知载荷必须是 JSON 对象')
    encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False)
    if len(encoded) > 8000:
        raise ValueError('A宝通知载荷序列化后不能超过 8000 字符')
    return encoded


def _read_notification_payload(encoded):
    try:
        payload = json.loads(encoded)
    except (TypeError, ValueError, RecursionError):
        return None
    return payload if isinstance(payload, dict) else None


class AbaoMemoryService:
    _worker_lock = threading.Lock()
    _worker_thread = None
    _group_answer_thread = None
    _digest_thread = None
    _worker_stop = None
    def __init__(self, database=None):
        self.database = database or get_database()

    @staticmethod
    def _username(username):
        value = str(username or '').strip()
        if not value or value == 'abao' or len(value) > 64:
            raise ValueError('A宝记忆用户无效')
        return value

    @staticmethod
    def _content(content):
        value = str(content or '').strip()
        if not value or len(value) > 4000:
            raise ValueError('记忆内容不能为空且不能超过 4000 个字符')
        return value

    @staticmethod
    def _safe_excerpt(value):
        text = str(value or '')[:2000]
        return '' if _SECRET.search(text) else text

    @staticmethod
    def _public(row):
        result = ({key: value for key, value in row.items() if not key.startswith('_')}
                  if isinstance(row, dict) else {key: row[key] for key in row.keys()})
        for key in ('created_at', 'updated_at', 'expires_at', 'next_at', 'delivered_at', 'claimed_until', 'last_sent_at'):
            if result.get(key) is not None and hasattr(result[key], 'isoformat'):
                result[key] = result[key].isoformat(sep=' ')
        return result

    def add_candidate(self, username, content, category='work', source_type='manual', source_id='', source_excerpt='', file_id=None, file_name='', require_source_enabled=False):
        username = self._username(username)
        content = self._content(content)
        if category not in _CATEGORIES or source_type not in _SOURCES:
            raise ValueError('记忆类别或来源无效')
        candidate_id = uuid.uuid4().hex
        with self.database.transaction() as session:
            preference = None
            if source_id or require_source_enabled:
                from models.storage.database import insert_missing
                insert_missing(session, AbaoPreference, {'username': username, 'source_settings_json': '{}',
                    'reminders_enabled': 1, 'quiet_start': '22:00', 'quiet_end': '08:00'})
                preference = session.get(AbaoPreference, username, with_for_update=True)
            if require_source_enabled:
                settings = json.loads(preference.source_settings_json) if preference and preference.source_settings_json else {}
                if not settings.get(source_type, _DEFAULT_SOURCES.get(source_type, False)):
                    return None
            if source_id:
                existing = session.scalar(select(AbaoCandidate).where(and_(
                    AbaoCandidate.username == username, AbaoCandidate.source_type == source_type,
                    AbaoCandidate.source_id == str(source_id)[:128])).limit(1))
                if existing:
                    return {'id': existing.id, 'username': username, 'category': existing.category,
                            'content': existing.content, 'source_type': source_type, 'status': existing.status}
                remembered = session.scalar(select(AbaoMemory).where(and_(
                    AbaoMemory.username == username, AbaoMemory.source_type == source_type,
                    AbaoMemory.source_id == str(source_id)[:128])).limit(1))
                if remembered:
                    return {'id': remembered.id, 'username': username, 'category': remembered.category,
                            'content': remembered.content, 'source_type': source_type, 'status': remembered.status}
            session.add(AbaoCandidate(id=candidate_id, username=username, category=category,
                                      content=content, source_type=source_type,
                                      source_id=str(source_id or '')[:128],
                                      source_excerpt=self._safe_excerpt(source_excerpt),
                                      file_id=str(file_id or '')[:32] or None,
                                      file_name=str(file_name or '')[:255], status='pending'))
        return {'id': candidate_id, 'username': username, 'category': category,
                'content': content, 'source_type': source_type,
                'source_excerpt': self._safe_excerpt(source_excerpt), 'status': 'pending'}

    def save_memory(self, username, content, category='work', source_type='manual', source_id='',
                    source_excerpt='', file_id=None, file_name='', require_source_enabled=False,
                    confidence=100):
        username = self._username(username)
        content = self._content(content)
        if category not in _CATEGORIES or source_type not in _SOURCES:
            raise ValueError('记忆类别或来源无效')
        memory_id = uuid.uuid4().hex
        source_id = str(source_id or '')[:128]
        with self.database.transaction() as session:
            preference = None
            if source_id or require_source_enabled:
                from models.storage.database import insert_missing
                insert_missing(session, AbaoPreference, {'username': username, 'source_settings_json': '{}',
                    'reminders_enabled': 1, 'quiet_start': '22:00', 'quiet_end': '08:00'})
                preference = session.get(AbaoPreference, username, with_for_update=True)
            if require_source_enabled:
                settings = json.loads(preference.source_settings_json) if preference and preference.source_settings_json else {}
                if not settings.get(source_type, _DEFAULT_SOURCES.get(source_type, False)):
                    return None
            if source_id:
                existing = session.scalar(select(AbaoMemory).where(and_(
                    AbaoMemory.username == username, AbaoMemory.source_type == source_type,
                    AbaoMemory.source_id == source_id)).limit(1).with_for_update())
                if existing:
                    if existing.status == 'deleted':
                        return None
                    result = self._public(existing.__dict__)
                    result['created'] = False
                    return result
                suppressed = session.scalar(select(AbaoCandidate).where(and_(
                    AbaoCandidate.username == username, AbaoCandidate.source_type == source_type,
                    AbaoCandidate.source_id == source_id,
                    AbaoCandidate.status.in_(['rejected', 'deleted']))).limit(1))
                if suppressed:
                    return None
                pending = session.scalar(select(AbaoCandidate).where(and_(
                    AbaoCandidate.username == username, AbaoCandidate.source_type == source_type,
                    AbaoCandidate.source_id == source_id, AbaoCandidate.status == 'pending'
                )).limit(1).with_for_update())
                if pending:
                    pending.status = 'accepted'
                    pending.content = ''
                    pending.source_excerpt = ''
                    pending.file_id = None
                    pending.file_name = ''
            session.add(AbaoMemory(id=memory_id, username=username, category=category,
                content=content, status='active', source_type=source_type, source_id=source_id,
                source_excerpt=self._safe_excerpt(source_excerpt),
                file_id=str(file_id or '')[:32] or None, file_name=str(file_name or '')[:255],
                confidence=max(0, min(int(confidence), 100))))
        return {'id': memory_id, 'username': username, 'category': category, 'content': content,
                'source_type': source_type, 'source_id': source_id,
                'source_excerpt': self._safe_excerpt(source_excerpt),
                'file_id': str(file_id or '')[:32] or None, 'file_name': str(file_name or '')[:255],
                'status': 'active', 'confidence': max(0, min(int(confidence), 100)), 'created': True}

    def capture_if_enabled(self, username, source_type, source_id, content, category='work', source_excerpt='', file_id=None, file_name=''):
        username = self._username(username)
        if source_type not in _DEFAULT_SOURCES or source_type == 'manual':
            raise ValueError('记忆来源无效')
        if not str(content or '').strip():
            return None
        return self.save_memory(username, content, category, source_type, source_id, source_excerpt,
                                file_id, file_name, require_source_enabled=True, confidence=80)

    def capture_activity_summary(self, username, modules, period=None):
        username = self._username(username)
        period = period or datetime.now().strftime('%Y-%m')
        for item in modules:
            visits = int(item.get('visits') or 0)
            if visits < 3:
                continue
            module = str(item.get('module') or item.get('name') or '')[:64]
            name = str(item.get('name') or module)[:64]
            if not module:
                continue
            self.capture_if_enabled(username, 'activity', f'{period}:{module}',
                f'常用功能偏好：近 30 天常使用{name}（{visits} 次，{period}统计）',
                'preference', '根据个人模块访问次数汇总，不包含页面内容')
            self.create_follow_up(username, name, 'activity', f'help:{period}:{module}', kind='help_offer')
        return None

    def candidates(self, username):
        username = self._username(username)
        with self.database.transaction() as session:
            rows = session.execute(select(AbaoCandidate).where(and_(
                AbaoCandidate.username == username, AbaoCandidate.status == 'pending'
            )).order_by(AbaoCandidate.created_at.desc()).limit(100)).scalars().all()
            return [self._public(row.__dict__) for row in rows]

    def preview_backfill(self, username, source_type, limit=100):
        username = self._username(username)
        if source_type not in {'abao', 'chat', 'knowledge'}:
            raise ValueError('历史回填来源无效；WiChat 讨论需逐条选择消息')
        if not self.preferences(username)['sources'].get(source_type):
            raise ValueError('请先启用对应的记忆来源')
        limit = max(1, min(int(limit), 100))
        items = []
        with self.database.transaction() as session:
            if source_type == 'chat':
                rows = session.execute(select(SessionMessage, UserSession.session_name).join(
                    UserSession, UserSession.session_id == SessionMessage.session_id).where(
                    UserSession.username == username).order_by(SessionMessage.id.desc()).limit(1000)).all()
                for row, session_name in rows:
                    try:
                        message = json.loads(row.payload_json)
                    except (TypeError, ValueError):
                        continue
                    content = str(message.get('content') or '').strip()
                    if message.get('role') != 'user' or not content:
                        continue
                    items.append({'source_id': str(row.id), 'content': f'智能对话历史问题：{content[:3500]}',
                                  'source_excerpt': f'会话：{str(session_name or row.session_id)[:160]}',
                                  'created_at': None})
                    if len(items) >= limit:
                        break
            elif source_type == 'knowledge':
                rows = session.execute(select(KnowledgeSearchHistory).where(
                    KnowledgeSearchHistory.username == username).order_by(
                    KnowledgeSearchHistory.searched_at.desc()).limit(limit * 3)).scalars().all()
                for row in rows:
                    query = str(row.query or '').strip()
                    if not query:
                        continue
                    items.append({'source_id': uuid.uuid5(uuid.NAMESPACE_URL,
                                      f'{username}:knowledge:{query}').hex,
                                  'content': f'知识库历史检索：{query[:3500]}',
                                  'source_excerpt': '历史知识库检索词',
                                  'created_at': row.searched_at})
                    if len(items) >= limit:
                        break
            else:
                key = '|'.join(sorted((username, 'abao')))
                conversation_id = session.scalar(select(ChatConversation.id).where(
                    ChatConversation.direct_key == key).limit(1))
                if conversation_id:
                    rows = session.execute(select(WiChatMessage).where(and_(
                        WiChatMessage.conversation_id == conversation_id,
                        WiChatMessage.sender == username, WiChatMessage.recalled_at.is_(None))).order_by(WiChatMessage.id.desc()).limit(limit * 3)).scalars().all()
                    for row in rows:
                        content = str(row.body or '').strip()
                        if not content:
                            continue
                        items.append({'source_id': f'{conversation_id}:{row.id}',
                                      'content': f'A宝历史对话：{content[:3500]}',
                                      'source_excerpt': 'A宝一对一私聊',
                                      'created_at': row.created_at})
                        if len(items) >= limit:
                            break
        for item in items:
            if item.get('created_at') and hasattr(item['created_at'], 'isoformat'):
                item['created_at'] = item['created_at'].isoformat(sep=' ')
        return items

    def import_backfill(self, username, source_type, source_ids):
        username = self._username(username)
        if not isinstance(source_ids, list) or not source_ids or len(source_ids) > 100:
            raise ValueError('请选择 1 到 100 条历史记录')
        selected = {str(value)[:128] for value in source_ids if str(value).strip()}
        if not selected:
            raise ValueError('请选择历史记录')
        available = {item['source_id']: item for item in self.preview_backfill(username, source_type, 100)}
        missing = selected - available.keys()
        if missing:
            raise ValueError('部分历史记录已不可用，请重新预览')
        created = 0
        suppressed = 0
        for source_id in selected:
            item = available[source_id]
            candidate = self.capture_if_enabled(username, source_type, source_id, item['content'],
                                                'work', item['source_excerpt'])
            if candidate and candidate.get('created'):
                created += 1
            else:
                suppressed += 1
        return {'created_count': created, 'suppressed_count': suppressed}

    def accept_candidate(self, username, candidate_id, content=None):
        username = self._username(username)
        with self.database.transaction() as session:
            row = session.scalar(select(AbaoCandidate).where(and_(
                AbaoCandidate.id == str(candidate_id), AbaoCandidate.username == username,
                AbaoCandidate.status == 'pending')).with_for_update())
            if row is None:
                raise LookupError('记忆候选不存在或已处理')
            value = self._content(content if content is not None else row.content)
            memory_id = uuid.uuid4().hex
            source_type, source_id = row.source_type, row.source_id
            source_excerpt, file_id, file_name = row.source_excerpt, row.file_id, row.file_name
            session.add(AbaoMemory(id=memory_id, username=username, category=row.category,
                                   content=value, status='active', source_type=row.source_type,
                                   source_id=row.source_id, source_excerpt=row.source_excerpt,
                                   file_id=row.file_id, file_name=row.file_name, confidence=100))
            row.status = 'accepted'
            row.content = ''
            row.source_excerpt = ''
            row.file_id = None
            row.file_name = ''
            return {'id': memory_id, 'category': row.category, 'content': value,
                    'source_type': source_type, 'source_id': source_id,
                    'source_excerpt': source_excerpt, 'file_id': file_id,
                    'file_name': file_name, 'status': 'active'}

    def reject_candidate(self, username, candidate_id):
        username = self._username(username)
        with self.database.transaction() as session:
            row = session.scalar(select(AbaoCandidate).where(and_(
                AbaoCandidate.id == str(candidate_id), AbaoCandidate.username == username,
                AbaoCandidate.status == 'pending')).with_for_update())
            if row is None:
                return False
            row.status = 'rejected'
            row.content = ''
            row.source_excerpt = ''
            row.file_id = None
            row.file_name = ''
            return True

    def list_memories(self, username, query='', category='', offset=0, limit=50, source_type='', include_inactive=False):
        username = self._username(username)
        offset = max(0, min(int(offset), 100000))
        limit = max(1, min(int(limit), 100))
        conditions = [AbaoMemory.username == username]
        conditions.append(AbaoMemory.status.in_(['active', 'inactive']) if include_inactive else AbaoMemory.status == 'active')
        if category:
            if category not in _CATEGORIES:
                raise ValueError('记忆类别无效')
            conditions.append(AbaoMemory.category == category)
        if source_type:
            if source_type not in _SOURCES:
                raise ValueError('记忆来源无效')
            conditions.append(AbaoMemory.source_type == source_type)
        if query:
            conditions.append(AbaoMemory.content.contains(str(query)[:100]))
        with self.database.transaction() as session:
            rows = session.execute(select(AbaoMemory).where(and_(*conditions)).order_by(
                AbaoMemory.updated_at.desc(), AbaoMemory.id.desc()).offset(offset).limit(limit)).scalars().all()
            return [self._public(row.__dict__) for row in rows]

    def recall(self, username, query, limit=8):
        username = self._username(username)
        text = str(query or '').casefold()
        tokens = re.findall(r'[a-z0-9_]{2,}', text)
        for run in re.findall(r'[\u4e00-\u9fff]+', text):
            tokens.extend(run[index:index + 2] for index in range(len(run) - 1))
        tokens = [token for token in dict.fromkeys(tokens) if token not in _MEMORY_STOPWORDS][:24]
        if not tokens:
            return []
        preferences = self.preferences(username)
        allowed_sources = ['manual', *(source for source, enabled in preferences['sources'].items() if enabled)]
        conditions = [AbaoMemory.username == username, AbaoMemory.status == 'active',
                      AbaoMemory.source_type.in_(allowed_sources)]
        with self.database.transaction() as session:
            rows = session.execute(select(AbaoMemory).where(and_(*conditions)).order_by(
                AbaoMemory.updated_at.desc()).limit(500)).scalars().all()
            matches = []
            for row in rows:
                content = row.content.casefold()
                score = sum(1 for token in tokens if token in content)
                if score:
                    matches.append((score, row.updated_at, row))
            matches.sort(key=lambda item: (item[0], item[1] or datetime.min), reverse=True)
            return [self._public(row.__dict__) for _, _, row in matches[:max(1, min(int(limit), 12))]]

    def answer_memory_snapshot(self, username):
        from models.wichat.entities import AbaoMemoryDigest
        from models.wichat.memory_digest import digest_items

        username = self._username(username)
        enabled = self.preferences(username)['sources']
        sources = ['manual', *(key for key, on in enabled.items() if on)]
        with self.database.transaction() as session:
            rows = session.scalars(select(AbaoMemory).where(
                AbaoMemory.username == username, AbaoMemory.status == 'active',
                AbaoMemory.source_type.in_(sources),
            ).order_by(AbaoMemory.updated_at.desc(), AbaoMemory.id.desc()).limit(500)).all()
            originals = {row.id: self._public(row.__dict__) for row in rows}
            digests = session.scalars(select(AbaoMemoryDigest).where(
                AbaoMemoryDigest.username == username)).all()
            summaries = [item for row in digests for item in
                         digest_items(row.category, json.loads(row.topics_json), originals)]
        return summaries, originals

    def update_memory(self, username, memory_id, content, category=None, expected_version=None):
        username = self._username(username)
        value = self._content(content)
        if category is not None and category not in _CATEGORIES:
            raise ValueError('记忆类别无效')
        with self.database.transaction() as session:
            row = session.scalar(select(AbaoMemory).where(and_(
                AbaoMemory.id == str(memory_id), AbaoMemory.username == username,
                AbaoMemory.status.in_(['active', 'inactive']))).with_for_update())
            if row is None:
                raise LookupError('记忆不存在')
            if expected_version is not None and int(expected_version) != row.version:
                raise AbaoMemoryConflictError('记忆已被其他操作更新，请刷新后重试')
            row.content = value
            if category is not None:
                row.category = category
            row.updated_at = datetime.now().replace(microsecond=0)
            row.version += 1
            return self._public(row.__dict__)

    def set_memory_status(self, username, memory_id, status):
        username = self._username(username)
        if status not in {'active', 'inactive'}:
            raise ValueError('记忆状态无效')
        with self.database.transaction() as session:
            row = session.scalar(select(AbaoMemory).where(and_(AbaoMemory.id == str(memory_id),
                AbaoMemory.username == username, AbaoMemory.status.in_(['active', 'inactive']))).with_for_update())
            if row is None:
                return False
            row.status = status
            row.updated_at = datetime.now().replace(microsecond=0)
            row.version += 1
            return True

    def bulk_delete(self, username, category=''):
        username = self._username(username)
        if category and category not in _CATEGORIES:
            raise ValueError('记忆类别无效')
        with self.database.transaction() as session:
            rows = session.scalars(select(AbaoMemory).where(AbaoMemory.username == username,
                AbaoMemory.status.in_(['active', 'inactive']), *( [AbaoMemory.category == category] if category else [])).with_for_update()).all()
            for row in rows:
                row.status = 'deleted'
                row.content = ''
                row.source_excerpt = ''
                row.file_id = None
                row.file_name = ''
                row.updated_at = datetime.now().replace(microsecond=0)
            return len(rows)

    def export_memories(self, username):
        items, offset = [], 0
        while True:
            page = self.list_memories(username, offset=offset, limit=100, include_inactive=True)
            items.extend(page)
            if len(page) < 100:
                return items
            offset += len(page)

    def delete_memory(self, username, memory_id):
        username = self._username(username)
        with self.database.transaction() as session:
            row = session.scalar(select(AbaoMemory).where(and_(AbaoMemory.id == str(memory_id),
                AbaoMemory.username == username, AbaoMemory.status.in_(['active', 'inactive']))).with_for_update())
            if row is None:
                return False
            row.status = 'deleted'
            row.content = ''
            row.source_excerpt = ''
            row.file_id = None
            row.file_name = ''
            row.updated_at = datetime.now().replace(microsecond=0)
            return True

    def preferences(self, username):
        username = self._username(username)
        with self.database.transaction() as session:
            row = session.get(AbaoPreference, username)
            settings = json.loads(row.source_settings_json) if row and row.source_settings_json else {}
            return {'sources': {**_DEFAULT_SOURCES, **settings},
                    'reminders_enabled': bool(row.reminders_enabled) if row else True,
                    'task_alerts_enabled': bool(row.task_alerts_enabled) if row else True,
                    'quiet_start': row.quiet_start if row else '22:00',
                    'quiet_end': row.quiet_end if row else '08:00',
                    'proactive_daily_limit': row.proactive_daily_limit if row else 2,
                    'topic_gap_days': row.topic_gap_days if row else 3,
                    'max_follow_ups': row.max_follow_ups if row else 2}

    def create_follow_up(self, username, topic, source_type='abao', source_id='', kind='resolution', *, draft=False):
        username = self._username(username)
        value = str(topic or '').strip()
        if not value or len(value) > 500:
            raise ValueError('跟进内容不能为空且不能超过 500 个字符')
        if _SECRET.search(value):
            raise ValueError('跟进内容疑似包含密钥或口令，请先移除敏感信息')
        if source_type not in _SOURCES or kind not in {'resolution', 'help_offer'}:
            raise ValueError('跟进来源无效')
        follow_id = uuid.uuid4().hex
        with self.database.transaction() as session:
            from models.storage.database import insert_missing
            insert_missing(session, AbaoPreference, {'username': username, 'source_settings_json': '{}',
                'reminders_enabled': 1, 'quiet_start': '22:00', 'quiet_end': '08:00'})
            preference = session.get(AbaoPreference, username, with_for_update=True)
            settings = json.loads(preference.source_settings_json) if preference and preference.source_settings_json else {}
            if preference and not preference.reminders_enabled:
                return None
            if source_type != 'manual' and not settings.get(source_type, _DEFAULT_SOURCES.get(source_type, False)):
                return None
            gap_days = preference.topic_gap_days if preference else 3
            existing_topic = session.scalar(select(AbaoFollowUp).where(and_(
                AbaoFollowUp.username == username, AbaoFollowUp.topic == value,
                AbaoFollowUp.status.in_(['scheduled', 'waiting', 'sending']),
                AbaoFollowUp.created_at >= datetime.now().replace(microsecond=0) - timedelta(days=gap_days)
            )).order_by(AbaoFollowUp.created_at.desc()).limit(1).with_for_update())
            if existing_topic and not draft:
                return {'id': existing_topic.id, 'topic': existing_topic.topic, 'status': existing_topic.status}
            if source_id:
                existing = session.scalar(select(AbaoFollowUp).where(and_(AbaoFollowUp.username == username,
                    AbaoFollowUp.source_type == source_type, AbaoFollowUp.source_id == str(source_id)[:128])).limit(1))
                if existing:
                    return {'id': existing.id, 'topic': existing.topic, 'status': existing.status, 'kind': existing.kind}
            status = 'draft' if draft else 'scheduled'
            next_at = None if draft else datetime.now().replace(microsecond=0) + timedelta(days=gap_days)
            session.add(AbaoFollowUp(id=follow_id, username=username, topic=value,
                kind=kind, source_type=source_type, source_id=str(source_id or '')[:128], status=status,
                next_at=next_at, follow_count=0))
        return {'id': follow_id, 'topic': value, 'status': status, 'kind': kind}

    def capture_follow_up_if_needed(self, username, source_type, source_id, content):
        value = str(content or '').strip()
        if _SECRET.search(value) or re.search(r'[?？]|^(?:如何|怎么|怎样|为什么|是否|能否|可以)', value):
            return None
        if not re.search(r'(?:报错|失败|异常|故障|尚未解决|还没解决|待处理|没有解决|未解决)', value):
            return None
        topic = re.sub(r'\s+', ' ', value)[:500]
        return self.create_follow_up(username, topic, source_type, source_id)

    def list_follow_ups(self, username, limit=50):
        username = self._username(username)
        with self.database.transaction() as session:
            rows = session.execute(select(AbaoFollowUp).where(AbaoFollowUp.username == username)
                .order_by(AbaoFollowUp.created_at.desc()).limit(max(1, min(int(limit), 100)))).scalars().all()
            return [dict(self._public(row.__dict__), remind_at=(
                row.next_at.astimezone(beijing_time).strftime('%Y-%m-%dT%H:%M') if row.next_at else
                suggested_time(row.topic, now=row.created_at.astimezone(beijing_time)) if row.status == 'draft' else None
            )) for row in rows]

    def list_notifications(self, username, limit=50):
        username = self._username(username)
        with self.database.transaction() as session:
            rows = session.execute(select(AbaoOutbox).where(and_(AbaoOutbox.username == username,
                AbaoOutbox.status == 'failed', AbaoOutbox.event_type != 'birthday')).order_by(AbaoOutbox.created_at.desc()).limit(
                    max(1, min(int(limit), 100)))).scalars().all()
            result = []
            for row in rows:
                item = self._public(row.__dict__)
                payload = _read_notification_payload(row.payload_json)
                item['retryable'] = payload is not None
                if payload is None:
                    item.update(title='任务失败通知投递失败', reason='历史通知载荷已损坏，无法重新发送。')
                    result.append(item)
                    continue
                item['title'] = str(payload.get('title') or '任务失败通知投递失败')[:128]
                item['reason'] = str(payload.get('reason') or '可以重新尝试发送通知。')[:400]
                result.append(item)
            return result

    def retry_notification(self, username, notification_id):
        username = self._username(username)
        with self.database.transaction() as session:
            row = session.scalar(select(AbaoOutbox).where(and_(AbaoOutbox.id == str(notification_id),
                AbaoOutbox.username == username, AbaoOutbox.status == 'failed', AbaoOutbox.event_type != 'birthday')).with_for_update())
            if row is None or _read_notification_payload(row.payload_json) is None:
                return False
            row.status = 'pending'
            row.attempts = 0
            row.claimed_until = None
            return True

    def update_follow_up(self, username, follow_id, status, *, remind_at=None):
        username = self._username(username)
        if status not in {'resolved', 'paused', 'dismissed', 'scheduled'}:
            raise ValueError('跟进状态无效')
        with self.database.transaction() as session:
            row = session.scalar(select(AbaoFollowUp).where(and_(AbaoFollowUp.id == str(follow_id),
                AbaoFollowUp.username == username)).with_for_update())
            if row is None:
                return False
            if status == 'scheduled':
                if row.status == 'draft' or remind_at is not None:
                    row.next_at = parse_remind_at(remind_at)
                else:
                    row.next_at = datetime.now().replace(microsecond=0) + timedelta(days=3)
                row.follow_count = 0
            row.status = status
            row.claimed_until = None
            return True

    def resolve_latest_follow_up(self, username, action, *, follow_id=None):
        username = self._username(username)
        operation = follow_up_action(action)
        if not operation:
            return False
        status, delay = operation
        with self.database.transaction() as session:
            eligible = [AbaoFollowUp.username == username,
                        AbaoFollowUp.status.in_(['scheduled', 'waiting', 'sending', 'sent', 'paused']
                                              if follow_id is not None else ['scheduled', 'waiting', 'sending'])]
            if follow_id is not None:
                eligible.append(AbaoFollowUp.id == follow_id)
            rows = session.scalars(select(AbaoFollowUp).where(*eligible).order_by(
                    AbaoFollowUp.created_at.desc()).limit(2).with_for_update()).all()
            if len(rows) != 1:
                return False
            row = rows[0]
            row.status = status
            if status == 'scheduled':
                row.next_at = datetime.now().replace(microsecond=0) + timedelta(days=delay)
                row.follow_count = 0
            row.claimed_until = None
            return True

    def claim_due_follow_up(self):
        now = datetime.now().replace(microsecond=0)
        with self.database.transaction() as session:
            row = session.scalar(select(AbaoFollowUp).where(or_(
                and_(AbaoFollowUp.status == 'scheduled', AbaoFollowUp.next_at <= now,
                     AbaoFollowUp.follow_count < 5),
                and_(AbaoFollowUp.status == 'waiting', AbaoFollowUp.next_at <= now,
                     AbaoFollowUp.follow_count < 5),
                and_(AbaoFollowUp.status == 'sending', AbaoFollowUp.claimed_until <= now)
            )).order_by(AbaoFollowUp.next_at.asc()).limit(1).with_for_update())
            if row is None:
                return None
            from models.storage.database import insert_missing
            insert_missing(session, AbaoPreference, {'username': row.username, 'source_settings_json': '{}',
                'reminders_enabled': 1, 'quiet_start': '22:00', 'quiet_end': '08:00'})
            prefs = session.get(AbaoPreference, row.username, with_for_update=True)
            pref = json.loads(prefs.source_settings_json) if prefs and prefs.source_settings_json else {}
            if prefs and not prefs.reminders_enabled:
                row.status = 'paused'
                return None
            if row.source_type != 'manual' and not pref.get(row.source_type, _DEFAULT_SOURCES.get(row.source_type, False)):
                row.status = 'paused'
                return None
            if prefs:
                current = now.strftime('%H:%M')
                start, end = prefs.quiet_start, prefs.quiet_end
                quiet = start <= current < end if start <= end else current >= start or current < end
                if quiet:
                    next_day = now.date() + timedelta(days=1) if current >= start and start > end else now.date()
                    quiet_end = datetime.combine(next_day, datetime.strptime(end, '%H:%M').time())
                    row.next_at = quiet_end
                    return None
            day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            sent_today = session.scalar(select(func.count()).select_from(AbaoFollowUp).where(
                AbaoFollowUp.username == row.username, AbaoFollowUp.last_sent_at >= day_start)) or 0
            sending_now = session.scalar(select(func.count()).select_from(AbaoFollowUp).where(
                AbaoFollowUp.username == row.username, AbaoFollowUp.status == 'sending',
                AbaoFollowUp.claimed_until > now)) or 0
            if sent_today + sending_now >= (prefs.proactive_daily_limit if prefs else 2):
                row.next_at = day_start + timedelta(days=1)
                return None
            max_follow_ups = 1 if row.kind == 'help_offer' else (prefs.max_follow_ups if prefs else 2)
            if row.follow_count >= max_follow_ups:
                row.status = 'sent'
                row.next_at = None
                return None
            row.status = 'sending'
            row.claimed_until = now + timedelta(seconds=60)
            return {'id': row.id, 'username': row.username, 'topic': row.topic,
                    'source_type': row.source_type, 'kind': row.kind,
                    'follow_count': row.follow_count + 1, 'claimed_until': row.claimed_until,
                    'last_sent_at': row.last_sent_at}

    def finish_follow_up(self, follow_id, follow_count, delivered, claimed_until):
        now = datetime.now().replace(microsecond=0)
        with self.database.transaction() as session:
            row = session.scalar(select(AbaoFollowUp).where(AbaoFollowUp.id == follow_id).with_for_update())
            if row is None or row.status != 'sending' or row.claimed_until != claimed_until:
                return False
            self._finish_follow_up_row(session, row, follow_count, delivered, now)
            return True

    @staticmethod
    def _finish_follow_up_row(session, row, follow_count, delivered, now):
        row.claimed_until = None
        if not delivered:
            row.status = 'scheduled'
            row.next_at = now + timedelta(minutes=5)
            return
        row.follow_count = follow_count
        row.last_sent_at = now
        preference = session.get(AbaoPreference, row.username)
        max_follow_ups = 1 if row.kind == 'help_offer' else (preference.max_follow_ups if preference else 2)
        gap_days = preference.topic_gap_days if preference else 3
        row.status = 'sent' if follow_count >= max_follow_ups else 'waiting'
        row.next_at = None if row.status == 'sent' else now + timedelta(days=gap_days)

    def update_preferences(self, username, payload):
        username = self._username(username)
        sources = payload.get('sources', {})
        if not isinstance(sources, dict) or set(sources) - set(_DEFAULT_SOURCES) or any(type(v) is not bool for v in sources.values()):
            raise ValueError('来源设置格式无效')
        start = str(payload.get('quiet_start', '22:00'))
        end = str(payload.get('quiet_end', '08:00'))
        if not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', start) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', end):
            raise ValueError('静默时段格式应为 HH:MM')
        with self.database.transaction() as session:
            row = session.get(AbaoPreference, username, with_for_update=True)
            if row is None:
                row = AbaoPreference(username=username, source_settings_json='{}', reminders_enabled=1,
                    task_alerts_enabled=1,
                    quiet_start='22:00', quiet_end='08:00', proactive_daily_limit=2,
                    topic_gap_days=3, max_follow_ups=2)
                session.add(row)
            current = json.loads(row.source_settings_json or '{}')
            current.update(sources)
            row.source_settings_json = json.dumps(current, ensure_ascii=False)
            row.reminders_enabled = int(bool(payload.get('reminders_enabled', row.reminders_enabled)))
            task_alerts_enabled = payload.get('task_alerts_enabled', bool(row.task_alerts_enabled))
            if type(task_alerts_enabled) is not bool:
                raise ValueError('task_alerts_enabled 必须为布尔值')
            row.task_alerts_enabled = int(task_alerts_enabled)
            row.quiet_start = str(payload.get('quiet_start', row.quiet_start))
            row.quiet_end = str(payload.get('quiet_end', row.quiet_end))
            for key, default, minimum, maximum in (
                ('proactive_daily_limit', 2, 1, 10), ('topic_gap_days', 3, 1, 30), ('max_follow_ups', 2, 1, 5)
            ):
                value = payload.get(key, getattr(row, key, default))
                if type(value) is not int or not minimum <= value <= maximum:
                    raise ValueError(f'{key} 必须在 {minimum} 到 {maximum} 之间')
                setattr(row, key, value)
            if not row.reminders_enabled:
                session.execute(update(AbaoFollowUp).where(AbaoFollowUp.username == username,
                    AbaoFollowUp.status.in_(['scheduled', 'waiting'])).values(status='paused'))
        return self.preferences(username)

    def enqueue(self, event_key, username, event_type, payload):
        username = self._username(username)
        if event_type not in {'workflow_failed', 'scheduler_failed', 'follow_up'}:
            raise ValueError('A宝通知类型无效')
        from models.storage.database import insert_missing
        with self.database.transaction() as session:
            insert_missing(session, AbaoOutbox, {'id': uuid.uuid4().hex, 'event_key': str(event_key)[:191],
                'username': username, 'event_type': event_type,
                'payload_json': _notification_payload_json(payload), 'status': 'pending', 'attempts': 0})

    @staticmethod
    def enqueue_in_session(session, event_key, username, event_type, payload):
        if not username or username == 'scheduler':
            return
        from models.storage.database import insert_missing
        insert_missing(session, AbaoOutbox, {'id': uuid.uuid4().hex, 'event_key': str(event_key)[:191],
            'username': username, 'event_type': event_type,
            'payload_json': _notification_payload_json(payload), 'status': 'pending', 'attempts': 0})

    def claim_notification(self, *, include_birthdays=True):
        now = datetime.now().replace(microsecond=0)
        with self.database.transaction() as session:
            statement = select(AbaoOutbox).where(or_(
                and_(AbaoOutbox.status == 'pending', or_(AbaoOutbox.claimed_until.is_(None), AbaoOutbox.claimed_until <= now)),
                and_(AbaoOutbox.status == 'sending', AbaoOutbox.claimed_until < now)
            ))
            if not include_birthdays:
                statement = statement.where(AbaoOutbox.event_type != 'birthday')
            row = session.scalar(statement.order_by(AbaoOutbox.created_at.asc()).limit(1).with_for_update())
            if row is None:
                return None
            if _read_notification_payload(row.payload_json) is None:
                row.status = 'failed'
                row.claimed_until = None
                logger.warning('A宝通知载荷已损坏，终止投递: event_id=%s', row.id)
                return None
            row.status = 'sending'
            row.attempts += 1
            row.claimed_until = now + timedelta(seconds=60)
            return {'id': row.id, 'username': row.username, 'event_type': row.event_type,
                    'payload_json': row.payload_json, 'attempts': row.attempts}

    def finish_notification(self, notification_id, attempts, delivered):
        with self.database.transaction() as session:
            row = session.scalar(select(AbaoOutbox).where(AbaoOutbox.id == notification_id).with_for_update())
            if row is None or row.status != 'sending' or row.attempts != attempts:
                return False
            row.status = 'delivered' if delivered else ('failed' if attempts >= 8 else 'pending')
            row.claimed_until = None if delivered or attempts >= 8 else datetime.now().replace(microsecond=0) + timedelta(seconds=min(2 ** attempts, 300))
            row.delivered_at = datetime.now().replace(microsecond=0) if delivered else None
            return True

    @staticmethod
    def _deliver_claimed(chat, model, job, body, client_id):
        from models.wichat.abao import ABAO_USERNAME
        from models.wichat.sync import enabled, lock_sync_clock, notify

        username = job['username']
        with chat.db.transaction():
            session = chat.db._local.session
            lock_sync_clock(session)
            row = session.get(model, job['id'], with_for_update=True)
            if row is None or row.username != username or row.status != 'sending':
                return False
            if model is AbaoOutbox and row.attempts != job['attempts']:
                return False
            if model is AbaoFollowUp and (row.follow_count + 1 != job['follow_count'] or row.claimed_until != job['claimed_until']):
                return False
            conversation_id = chat.ensure_abao_conversation(username)
            if not chat.find_message_by_client_id(conversation_id, ABAO_USERNAME, client_id):
                chat.send(conversation_id, ABAO_USERNAME, body, client_id)
            if model is AbaoFollowUp:
                AbaoMemoryService._finish_follow_up_row(session, row, job['follow_count'], True,
                                                       datetime.now().replace(microsecond=0))
        if enabled():
            notify({username})
        return True

    @classmethod
    def start_notification_worker(cls, interval=2, run_scheduled_posts=False):
        with cls._worker_lock:
            if cls._worker_thread and cls._worker_thread.is_alive():
                return
            cls._worker_stop = threading.Event()
            stop = cls._worker_stop
            def run():
                from models.wichat.birthday import deliver_birthday, schedule_birthdays

                failures = 0
                next_scheduled_scan = 0
                while not stop.is_set():
                    try:
                        service = cls()
                        if run_scheduled_posts and time.monotonic() >= next_scheduled_scan:
                            next_scheduled_scan = time.monotonic() + 30
                            try:
                                schedule_birthdays(service)
                            except Exception:
                                logger.exception('生日任务扫描失败')
                            try:
                                from models.wichat.group_automation import run_scheduled_group_posts
                                from models.wichat.service import WiChatService
                                run_scheduled_group_posts(WiChatService())
                            except Exception:
                                logger.exception('A宝讨论组定时投递失败')
                        item = service.claim_notification(include_birthdays=run_scheduled_posts)
                        if item is None:
                            follow = service.claim_due_follow_up()
                            failures = 0
                            if follow is None:
                                stop.wait(interval)
                                continue
                            try:
                                chat = __import__('models.wichat.service', fromlist=['WiChatService']).WiChatService()
                                client_id = f"abao-followup-{follow['id']}-{follow['follow_count']}"
                                if follow['last_sent_at']:
                                    client_id += follow['last_sent_at'].strftime('-%Y%m%d%H%M%S')
                                if follow['kind'] == 'help_offer':
                                    body = (f"我注意到你最近常使用“{follow['topic']}”。需要我帮你整理常用入口、资料或操作步骤吗？"
                                            "\n回复“不要再提醒”可关闭这类主动帮助。")
                                else:
                                    body = (f"想跟进一下：{follow['topic']}\n现在有进展了吗？需要我帮你整理下一步吗？"
                                            "\n回复“已解决”结束跟进，或说“不要再提醒”。")
                                service._deliver_claimed(chat, AbaoFollowUp, follow, body, client_id)
                            except Exception:
                                logger.exception('A宝主动跟进投递失败: follow_up_id=%s', follow['id'])
                                service.finish_follow_up(follow['id'], follow['follow_count'], False, follow['claimed_until'])
                            continue
                        failures = 0
                        try:
                            payload = json.loads(item['payload_json'])
                            if item['event_type'] == 'birthday':
                                from models.wichat.service import WiChatService
                                deliver_birthday(WiChatService(), item, payload)
                                continue
                            preference = service.preferences(item['username'])
                            source = 'workflow' if item['event_type'] == 'workflow_failed' else 'scheduler'
                            if not preference['task_alerts_enabled'] or not preference['sources'].get(source, False):
                                service.finish_notification(item['id'], item['attempts'], True)
                                continue
                            chat = __import__('models.wichat.service', fromlist=['WiChatService']).WiChatService()
                            client_id = f"abao-event-{item['id']}"
                            title = str(payload.get('title') or '任务运行异常')[:128]
                            reason = str(payload.get('reason') or '请打开任务运行详情查看。')[:400]
                            detail = str(payload.get('detail_url') or '')[:300]
                            body = f"{title}\n{reason}" + (f"\n查看详情：{detail}" if detail else '')
                            service._deliver_claimed(chat, AbaoOutbox, item, body, client_id)
                            service.finish_notification(item['id'], item['attempts'], True)
                        except Exception:
                            logger.exception('A宝通知投递失败: event_id=%s', item['id'])
                            service.finish_notification(item['id'], item['attempts'], False)
                    except Exception as exc:
                        from sqlalchemy.exc import ProgrammingError
                        failures = min(failures + 1, 6)
                        delay = 300 if isinstance(exc, ProgrammingError) else min(60, max(1, interval) * 2 ** failures)
                        logger.exception('A宝通知发件箱读取失败，%s 秒后重试', delay)
                        stop.wait(delay)
            cls._worker_thread = threading.Thread(target=run, name='jxai-abao-outbox', daemon=True)
            cls._worker_thread.start()
            if run_scheduled_posts and not (cls._digest_thread and cls._digest_thread.is_alive()):
                def summarize():
                    from models.wichat.memory_digest import run_daily_digests

                    while not stop.is_set():
                        try:
                            run_daily_digests(cls(), stop)
                        except Exception:
                            logger.exception('A宝每日摘要扫描失败')
                        stop.wait(300)

                cls._digest_thread = threading.Thread(target=summarize, name='jxai-abao-digest', daemon=True)
                cls._digest_thread.start()
            if run_scheduled_posts and not (cls._group_answer_thread and cls._group_answer_thread.is_alive()):
                def answer_groups():
                    from models.wichat.group_answer import run_group_answer
                    from models.wichat.service import WiChatService

                    while not stop.is_set():
                        try:
                            run_group_answer(WiChatService())
                        except Exception:
                            logger.exception('A宝讨论组补答失败')
                        stop.wait(15)

                cls._group_answer_thread = threading.Thread(target=answer_groups, name='jxai-abao-group-answer', daemon=True)
                cls._group_answer_thread.start()

    @classmethod
    def stop_notification_worker(cls):
        with cls._worker_lock:
            stop, thread = cls._worker_stop, cls._worker_thread
            answer_thread = cls._group_answer_thread
            digest_thread = cls._digest_thread
            if stop:
                stop.set()
        if thread and thread is not threading.current_thread():
            thread.join(timeout=10)
        if answer_thread and answer_thread is not threading.current_thread():
            answer_thread.join(timeout=10)
        if digest_thread and digest_thread is not threading.current_thread():
            digest_thread.join(timeout=10)
        with cls._worker_lock:
            if cls._digest_thread is digest_thread and digest_thread and not digest_thread.is_alive():
                cls._digest_thread = None
            if cls._worker_thread is thread:
                cls._worker_thread = None
                cls._worker_stop = None
            if cls._group_answer_thread is answer_thread and not (answer_thread and answer_thread.is_alive()):
                cls._group_answer_thread = None


"""Published knowledge, search statistics and deferred text extraction."""

import hashlib
import logging
import math
import threading
from time import perf_counter
import uuid
from datetime import date, datetime, time, timedelta

from sqlalchemy import delete, exists, func, or_, select, update
from sqlalchemy.exc import IntegrityError

from client.chromadb_client import get_chroma_db
from models.rag.budget import RetrievalStopped, checkpoint, trace_id
from models.rag.publication import (
    CURRENT_PARENT, KnowledgePublication, delete_knowledge_parents, enqueue_knowledge_cleanup,
    prepare_knowledge_parents, process_knowledge_cleanup, save_current_fingerprint,
    save_knowledge_parents, write_knowledge_chunks,
)
from models.rag.scope import is_published_knowledge_chunk, published_knowledge_ids
from models.rag.index import (
    _InvertedIndex, _RAG_BM25_B, _RAG_BM25_K1, _RRF_K, _extract_keywords, _get_rag_index,
)
from models.document_import.diagnostics import chunk_diagnostics, describe_chunking
from models.document_import.chunking import split_records, split_text, fit_prepared_records_to_token_limit
from models.document_import.service import extract_chat_text
from models.document_import.limits import IngestionLimitError, is_archive_upload, validate_upload, check_text
from models.files.entities import StoredFile
from models.files.storage import FileStorageError, FileStorageService
from models.manager.entities import User
from models.wichat.abao import ABAO_USERNAME
from models.knowledge_base.categories import (
    CATEGORIES, LEGACY_COLLECTIONS, category_for_collection, selected_category,
)
from models.knowledge_base.entities import KnowledgeItem, KnowledgeLike, KnowledgeQuery, KnowledgeSearchDaily, KnowledgeAttachment, KnowledgeSearchHistory
from models.storage.database import get_database, insert_missing
from models.wichat.entities import ChatAttachment, ChatHidden, ChatMember, ChatMessage

logger = logging.getLogger(__name__)
MAX_TEXT_LENGTH = 50000
MAX_EXTRACTED_CONTENT_LENGTH = 100000
MAX_FILE_BYTES = 100 * 1024 * 1024
_KNOWLEDGE_TITLE_WEIGHT = 0.5
_KNOWLEDGE_CONTENT_WEIGHT = 0.25
_KNOWLEDGE_VECTOR_WEIGHT = 0.25


def _rank_positions(scores, reverse=True):
    rows = [(item_id, float(score)) for item_id, score in scores.items()
            if math.isfinite(float(score))]
    rows.sort(key=lambda row: (-row[1] if reverse else row[1], row[0]))
    ranks = {}
    previous_score = None
    rank = 0
    for position, (item_id, score) in enumerate(rows, 1):
        if position == 1 or score != previous_score:
            rank = position
            previous_score = score
        ranks[item_id] = rank
    return ranks


class DuplicateKnowledgeWarning(Exception):
    def __init__(self, duplicates):
        self.duplicates = duplicates


def _summary(item):
    return {
        'id': item.id, 'title': item.title, 'kind': item.kind,
        'collection_name': item.collection_name,
        'category': category_for_collection(item.collection_name)['key'],
        'category_label': category_for_collection(item.collection_name)['label'],
        'created_by': item.created_by, 'status': item.status, 'error': item.error,
        'file_id': item.file_id, 'heat': item.heat, 'search_count': item.search_count,
        'view_count': item.view_count, 'like_count': item.like_count,
        'preview': item.content[:240],
        'created_at': item.created_at.isoformat(sep=' ') if item.created_at else None,
    }


def _summaries(session, items, username):
    items = list(items)
    authors = {item.created_by for item in items}
    author_names = dict(session.execute(select(User.username, User.full_name).where(
        User.username.in_(authors))).all()) if authors else {}
    liked_ids = set(session.scalars(select(KnowledgeLike.item_id).where(
        KnowledgeLike.username == username,
        KnowledgeLike.item_id.in_([item.id for item in items])))) if items and username else set()
    return [dict(_summary(item), liked=item.id in liked_ids,
                 created_by_full_name=author_names.get(item.created_by) or '') for item in items]


class KnowledgeBaseService:
    def __init__(self, database=None, files=None, chroma_getter=None):
        self.database = database or get_database()
        self.files = files or FileStorageService()
        self.chroma_getter = chroma_getter or get_chroma_db

    def ensure_collections(self):
        for category in CATEGORIES:
            self.chroma_getter(category['collection_name'])

    def create_text(self, username, title, content, category=None):
        title, content = str(title or '').strip(), str(content or '').strip()
        if not title or len(title) > 180 or not content or len(content) > MAX_TEXT_LENGTH:
            raise ValueError('标题或内容为空，或超过长度限制')
        collection_name = selected_category(category or 'other')['collection_name']
        item = KnowledgeItem(id=uuid.uuid4().hex, title=title, kind='text', content=content,
                             collection_name=collection_name, created_by=username, status='queued')
        with self.database.transaction() as session:
            session.add(item)
            session.flush()
            result = _summary(item)
            result['created_by_full_name'] = session.scalar(select(User.full_name).where(
                User.username == item.created_by)) or ''
        wake_worker()
        return result

    def create_entry(self, username, title, content, attachments, category=None, ocr_images=False):
        title, content = str(title or '').strip(), str(content or '').strip()
        if not title or len(title) > 180:
            raise ValueError('知识标题不能为空且不能超过 180 字')
        if len(content) > MAX_TEXT_LENGTH or not content and not attachments:
            raise ValueError('请输入知识内容或添加附件，文本不能超过长度限制')
        if len(attachments) > 10:
            raise ValueError('最多上传 10 个附件')
        if sum(len(data) for _, _, data in attachments) > MAX_FILE_BYTES:
            raise ValueError('附件总大小不能超过 100 MiB')
        for filename, media_type, data in attachments:
            if not data or len(data) > MAX_FILE_BYTES:
                raise ValueError('附件为空或超过 100 MiB')
            validate_upload(filename, data, allow_archive=True)
        collection_name = selected_category(category or 'other')['collection_name']
        saved = [self.files.save_bytes(data, filename, media_type, created_by=username, source='knowledge')
                 for filename, media_type, data in attachments]
        item = KnowledgeItem(id=uuid.uuid4().hex, title=title, kind='file' if saved else 'text',
                             content=content, file_id=saved[0]['file_id'] if saved else None,
                             collection_name=collection_name, created_by=username, status='queued', ocr_images=int(bool(ocr_images)))
        with self.database.transaction() as session:
            session.add(item)
            session.flush([item])
            session.add_all(KnowledgeAttachment(item_id=item.id, file_id=file['file_id'], position=index)
                            for index, file in enumerate(saved))
            session.flush()
            result = _summary(item)
        wake_worker()
        return result

    def _find_duplicates(self, session, content, attachments=()):
        content = str(content or '').strip()
        attachment_names = {}
        for filename, _, data in attachments:
            attachment_names.setdefault(hashlib.sha256(bytes(data)).hexdigest(), set()).add(filename)
        duplicates = {'content': [], 'files': []}
        if content:
            matches = session.execute(select(KnowledgeItem.title, KnowledgeItem.content).where(
                KnowledgeItem.content == content)).all()
            duplicates['content'] = sorted({row.title for row in matches if row.content == content})
        if attachment_names:
            matches = session.execute(select(KnowledgeItem.title, StoredFile.storage_key).select_from(
                KnowledgeItem).outerjoin(KnowledgeAttachment,
                KnowledgeAttachment.item_id == KnowledgeItem.id).join(StoredFile, or_(
                    StoredFile.file_id == KnowledgeItem.file_id,
                    StoredFile.file_id == KnowledgeAttachment.file_id)).where(
                        StoredFile.storage_key.in_(attachment_names))).all()
            file_matches = {}
            for title, digest in matches:
                for filename in attachment_names.get(digest, ()):
                    file_matches.setdefault(filename, set()).add(title)
            duplicates['files'] = [
                {'filename': filename, 'titles': sorted(titles)}
                for filename, titles in sorted(file_matches.items())
            ]
        return duplicates

    def find_duplicates(self, content, attachments=()):
        with self.database.transaction() as session:
            return self._find_duplicates(session, content, attachments)

    def create_file(self, username, title, filename, media_type, data, category=None):
        return self.create_entry(username, title or filename, '', [(filename, media_type, data)], category)

    def publish_messages(self, username, conversation_id, message_ids, allow_duplicates=False):
        ids = []
        for value in message_ids or ():
            try:
                message_id = int(value)
            except (TypeError, ValueError):
                raise ValueError('消息 ID 无效') from None
            if message_id <= 0:
                raise ValueError('消息 ID 无效')
            if message_id not in ids:
                ids.append(message_id)
        if not ids:
            raise ValueError('消息 ID 无效')
        if len(ids) > 100:
            raise ValueError('一次最多发布 100 条消息')
        with self.database.transaction() as session:
            rows = session.scalars(select(ChatMessage).join(
                ChatMember, ChatMember.conversation_id == ChatMessage.conversation_id,
            ).where(ChatMessage.id.in_(ids), ChatMessage.conversation_id == conversation_id,
                    ChatMessage.sender == username, ChatMember.username == username,
                    ChatMessage.id > ChatMember.joined_after, ChatMessage.recalled_at.is_(None),
                    ~exists(select(ChatHidden.message_id).where(
                        ChatHidden.username == username, ChatHidden.message_id == ChatMessage.id))).order_by(ChatMessage.id).with_for_update()).all()
            messages = {row.id: row for row in rows}
            if len(messages) != len(ids):
                raise PermissionError('只能发布自己在当前会话中可见的消息')
            existing_items = {
                item.source_message_id: item for item in session.scalars(
                    select(KnowledgeItem).where(KnowledgeItem.source_message_id.in_(ids))).all()
            }
            sender_name = session.execute(select(User.full_name).where(
                User.username == username)).scalar()
            sender_label = f'{sender_name}（{username}）' if sender_name and sender_name != username else username
            attachment_ids = [message_id for message_id in ids if messages[message_id].attachment_id]
            attachments = {
                row.message_id: row for row in session.scalars(select(ChatAttachment).where(
                    ChatAttachment.message_id.in_(attachment_ids),
                    ChatAttachment.conversation_id == conversation_id,
                    ChatAttachment.expired_at.is_(None))).all()
            } if attachment_ids else {}
            prepared = []
            duplicates = {'content': [], 'files': []}
            for message_id in ids:
                if message_id in existing_items:
                    continue
                message = messages[message_id]
                body = str(message.body or '').strip()
                attachment = attachments.get(message_id)
                if message.attachment_id and attachment is None:
                    raise ValueError('附件已过期，无法发布')
                attachment_original = None
                attachment_data = None
                if attachment:
                    if attachment.file_id != message.attachment_id:
                        raise ValueError('附件已过期，无法发布')
                    original = self.files.get_file(attachment.file_id)
                    if not original:
                        raise ValueError('附件不存在，无法发布')
                    if original.get('wichat_expired'):
                        raise ValueError('附件已过期，无法发布')
                    attachment_original = original
                    attachment_data = self.files.read_bytes(attachment.file_id)
                    validate_upload(original['original_name'], attachment_data, allow_archive=True)
                if not body and attachment_original is None:
                    raise ValueError('消息没有可发布的内容')
                found = self._find_duplicates(session, body, [
                    (attachment_original['original_name'], attachment_original['media_type'], attachment_data)
                ] if attachment_original else ())
                for title in found['content']:
                    if title not in duplicates['content']:
                        duplicates['content'].append(title)
                for item in found['files']:
                    if item not in duplicates['files']:
                        duplicates['files'].append(item)
                parts = [f'发送人：{sender_label}']
                if body:
                    parts.append(body)
                if attachment_original:
                    parts.append(f"附件：{attachment_original['original_name']}")
                content = '\n\n'.join(parts)
                title = (body.splitlines()[0][:180] if body else attachment_original['original_name'][:180]) or 'WiChat 知识'
                prepared.append({
                    'message_id': message_id,
                    'body': body,
                    'title': title,
                    'content': content[:MAX_EXTRACTED_CONTENT_LENGTH],
                    'attachment': attachment_original,
                    'attachment_data': attachment_data,
                })
            if duplicates['content'] or duplicates['files']:
                if not allow_duplicates:
                    raise DuplicateKnowledgeWarning(duplicates)
            summaries = {}
            for item in existing_items.values():
                summaries[item.source_message_id] = _summary(item)
            for entry in prepared:
                file_id = None
                if entry['attachment']:
                    copied = self.files.save_bytes(entry['attachment_data'],
                        entry['attachment']['original_name'], entry['attachment']['media_type'],
                        created_by=username, source='knowledge')
                    file_id = copied['file_id']
                item = KnowledgeItem(id=uuid.uuid4().hex, title=entry['title'],
                                     kind='file' if file_id else 'text',
                                     content=entry['content'], file_id=file_id,
                                     source_message_id=entry['message_id'], created_by=username,
                                     status='queued',
                                     collection_name=selected_category('discussion')['collection_name'])
                session.add(item)
                try:
                    session.flush()
                except IntegrityError:
                    raise ValueError('其中一条消息已经发布到知识库') from None
                summaries[entry['message_id']] = _summary(item)
        wake_worker()
        return [summaries[message_id] for message_id in ids]

    def publish_message(self, username, conversation_id, message_id, allow_duplicates=False):
        return self.publish_messages(username, conversation_id, [message_id],
                                     allow_duplicates=allow_duplicates)[0]

    def lists(self, username, scope='hot', limit=30, author=None, offset=0, with_total=False):
        with self.database.transaction() as session:
            query = select(KnowledgeItem)
            if scope == 'mine':
                query = query.where(KnowledgeItem.created_by == username).order_by(KnowledgeItem.created_at.desc())
            elif scope == 'contributor':
                if not isinstance(author, str) or not author.strip():
                    raise ValueError('请选择知识贡献者')
                query = query.where(KnowledgeItem.created_by == author.strip()).order_by(KnowledgeItem.created_at.desc())
            elif scope == 'liked':
                query = query.join(KnowledgeLike, KnowledgeLike.item_id == KnowledgeItem.id).where(
                    KnowledgeLike.username == username).order_by(KnowledgeLike.created_at.desc())
            elif scope == 'hot':
                query = query.where(KnowledgeItem.heat > 0).order_by(
                    KnowledgeItem.heat.desc(), KnowledgeItem.created_at.desc())
                items = list(session.scalars(query.limit(limit)))
                if len(items) < limit:
                    fillers = session.scalars(select(KnowledgeItem).where(
                        KnowledgeItem.heat == 0).order_by(KnowledgeItem.title.asc(),
                                                          KnowledgeItem.id.asc()).limit(limit - len(items)))
                    items.extend(fillers)
                result = _summaries(session, items, username)
                return (result, len(items)) if with_total else result
            elif scope == 'all':
                query = query.order_by(KnowledgeItem.created_at.desc())
                items = list(session.scalars(query.offset(offset).limit(limit)))
                result = _summaries(session, items, username)
                total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
                return (result, int(total)) if with_total else result
            else:
                raise ValueError('未知列表范围')
            result = _summaries(session, list(session.scalars(query.offset(offset).limit(limit))), username)
            return (result, len(result)) if with_total else result

    def leaderboard(self, limit=None):
        with self.database.transaction() as session:
            rows = session.execute(select(User.username, User.full_name,
                User.avatar_mode, User.avatar_preset, User.avatar_file_id,
                func.count(KnowledgeItem.id).label('uploads'),
                func.sum(KnowledgeItem.contributor_view_count).label('views'),
                func.sum(KnowledgeItem.search_count).label('searches'),
                func.sum(KnowledgeItem.like_count).label('likes')).select_from(User).outerjoin(
                    KnowledgeItem, User.username == KnowledgeItem.created_by).where(
                        User.username != ABAO_USERNAME).group_by(
                        User.username, User.full_name, User.avatar_mode,
                        User.avatar_preset, User.avatar_file_id)).all()
        result = [dict(username=row.username, full_name=row.full_name,
                       avatar_mode=row.avatar_mode, avatar_preset=row.avatar_preset,
                       avatar_file_id=row.avatar_file_id,
                       knowledge_count=int(row.uploads or 0),
                       retrieved_count=int(row.searches or 0),
                       like_count=int(row.likes or 0),
                       points=float(row.uploads or 0) + float(row.views or 0) + float(row.likes or 0) * 2)
                  for row in rows]
        return sorted(result, key=lambda row: (-row['points'], row['username']))[:limit]

    def statistics(self):
        today = date.today()
        first_day = today - timedelta(days=6)
        start_at = datetime.combine(first_day, time.min)
        with self.database.transaction() as session:
            totals = session.execute(select(
                func.count(KnowledgeItem.id),
                func.count(func.distinct(KnowledgeItem.created_by)),
                func.coalesce(select(func.sum(KnowledgeQuery.count)).scalar_subquery(), 0),
            )).one()
            category_rows = session.execute(select(
                KnowledgeItem.collection_name, func.count(KnowledgeItem.id),
            ).group_by(KnowledgeItem.collection_name)).all()
            daily_rows = session.execute(select(
                func.date(KnowledgeItem.created_at), func.count(KnowledgeItem.id),
                func.count(func.distinct(KnowledgeItem.created_by)),
                func.count(func.distinct(KnowledgeItem.collection_name)),
            ).where(KnowledgeItem.created_at >= start_at).group_by(
                func.date(KnowledgeItem.created_at))).all()

            search_rows = session.execute(select(KnowledgeSearchDaily.day, KnowledgeSearchDaily.count)
                .where(KnowledgeSearchDaily.day >= first_day)).all()

        searches_by_day = {day.isoformat(): int(count) for day, count in search_rows}
        counts_by_category = {name: int(count) for name, count in category_rows}
        category_counts = [{
            'key': category['key'], 'label': category['label'],
            'count': counts_by_category.pop(category['collection_name'], 0),
        } for category in CATEGORIES]
        category_counts.extend({
            'key': name, 'label': category_for_collection(name)['label'], 'count': count,
        } for name, count in counts_by_category.items())
        daily_counts = {
            (day.isoformat() if hasattr(day, 'isoformat') else str(day)): (int(count), int(people), int(categories))
            for day, count, people, categories in daily_rows if day is not None
        }
        return {
            'published_count': int(totals[0] or 0),
            'contributor_count': int(totals[1] or 0),
            'category_count': sum(1 for item in category_counts if item['count']),
            'search_count': int(totals[2] or 0),
            'daily': [
                {'date': (first_day + timedelta(days=offset)).isoformat(),
                 'count': daily_counts.get((first_day + timedelta(days=offset)).isoformat(), (0, 0, 0))[0],
                 'contributor_count': daily_counts.get((first_day + timedelta(days=offset)).isoformat(), (0, 0, 0))[1],
                 'category_count': daily_counts.get((first_day + timedelta(days=offset)).isoformat(), (0, 0, 0))[2],
                 'search_count': searches_by_day.get((first_day + timedelta(days=offset)).isoformat())}
                for offset in range(7)
            ],
            'categories': category_counts,
        }

    def popular_queries(self, limit=5):
        with self.database.transaction() as session:
            return [row.query for row in session.scalars(select(KnowledgeQuery).order_by(
                KnowledgeQuery.count.desc(), KnowledgeQuery.query).limit(limit))]

    def search_history(self, username, limit=10):
        with self.database.transaction() as session:
            return list(session.scalars(select(KnowledgeSearchHistory.query).where(
                KnowledgeSearchHistory.username == username).order_by(
                KnowledgeSearchHistory.searched_at.desc()).limit(limit)))

    def clear_search_history(self, username):
        with self.database.transaction() as session:
            session.execute(delete(KnowledgeSearchHistory).where(KnowledgeSearchHistory.username == username))

    def detail(self, username, item_id):
        with self.database.transaction() as session:
            item = session.get(KnowledgeItem, item_id)
            if item is None:
                raise ValueError('知识不存在')
            next_views = item.view_count + 1
            view_updates = {'view_count': KnowledgeItem.view_count + 1}
            if username != item.created_by:
                view_updates['contributor_view_count'] = KnowledgeItem.contributor_view_count + 1
            session.execute(update(KnowledgeItem).where(KnowledgeItem.id == item_id).values(**view_updates))
            liked = session.get(KnowledgeLike, (item_id, username)) is not None
            result = _summary(item)
            attachments = session.scalars(select(KnowledgeAttachment).where(
                KnowledgeAttachment.item_id == item_id).order_by(KnowledgeAttachment.position)).all()
            file_ids = [row.file_id for row in attachments] or ([item.file_id] if item.file_id else [])
            files = []
            for file_id in file_ids:
                try:
                    metadata = self.files.get_file(file_id)
                except FileStorageError as exc:
                    if str(exc) != '文件内容已丢失，请重新上传':
                        raise
                    metadata = self.files.get_file(file_id, allow_missing=True)
                if metadata:
                    files.append({'file_id': file_id, 'name': metadata['original_name'],
                                  'media_type': metadata['media_type'], 'missing': bool(metadata.get('content_missing'))})
            result.update(content=item.content, liked=liked, view_count=next_views, attachments=files)
            return result

    def file(self, item_id, file_id=None):
        with self.database.transaction() as session:
            item = session.get(KnowledgeItem, item_id)
            if item is None or not item.file_id:
                raise ValueError('知识文件不存在')
            selected = file_id or item.file_id
            if selected != item.file_id and session.get(KnowledgeAttachment, (item_id, selected)) is None:
                raise ValueError('知识文件不存在')
            return selected

    def edit(self, username, item_id, title, content, category):
        title, content = str(title or '').strip(), str(content or '').strip()
        if not title or len(title) > 180 or len(content) > MAX_TEXT_LENGTH:
            raise ValueError('标题或内容为空，或超过长度限制')
        collection_name = selected_category(category)['collection_name']
        token = uuid.uuid4().hex
        with self.database.transaction() as session:
            item = session.get(KnowledgeItem, item_id, with_for_update=True)
            if item is None:
                raise ValueError('知识不存在')
            if item.created_by != username:
                raise PermissionError('只能编辑自己发布的知识')
            if not content and not item.file_id:
                raise ValueError('请输入知识内容')
            item.title, item.content = title, content
            item.status, item.claim_id, item.claimed_at = 'processing', token, datetime.now()

        try:
            with self.database.transaction() as session:
                item = session.get(KnowledgeItem, item_id, with_for_update=True)
                if item is None or item.claim_id != token:
                    raise ValueError('知识已被其他操作修改')
                old_db = self.chroma_getter(item.collection_name)
                old_db.delete_documents_by_ids(old_db.get_documents_by_metadata({'item_id': item_id}).get('ids') or [])
                db = self.chroma_getter(collection_name)
                prepared = fit_prepared_records_to_token_limit(
                    [{'document': chunk, 'metadata': {}} for chunk in split_text(content)],
                    db.count_embedding_tokens, db.embedding_token_limit, 80)
                self._clear_knowledge_parents(session, item_id)
                if prepared:
                    fingerprint = write_knowledge_chunks(db, item_id, prepared, {
                        'file_id': item.file_id or '', 'collection_name': collection_name, 'title': title,
                    })
                    save_current_fingerprint(session, item_id, fingerprint)
                item.title, item.content, item.collection_name = title, content, collection_name
                item.status, item.error, item.claim_id, item.claimed_at = ('ready' if prepared else 'queued'), '', None, None
                session.flush()
                result = _summary(item)
        except Exception:
            self._mark_index_failed(item_id, token, '知识重新入库失败')
            raise
        if not prepared:
            wake_worker()
        return result

    @staticmethod
    def _clear_knowledge_parents(session, item_id):
        publication = session.get(KnowledgePublication, item_id)
        if publication is not None:
            session.delete(publication)
        delete_knowledge_parents(session, item_id)

    def _mark_index_failed(self, item_id, token, error):
        with self.database.transaction() as session:
            item = session.get(KnowledgeItem, item_id, with_for_update=True)
            if item and item.claim_id == token:
                self._clear_knowledge_parents(session, item_id)
                item.status, item.error = 'failed', error[:255]
                item.claim_id, item.claimed_at = None, None


    def references_file(self, file_id):
        with self.database.transaction() as session:
            return session.scalar(select(KnowledgeItem.id).where(or_(
                KnowledgeItem.file_id == file_id,
                exists(select(KnowledgeAttachment.item_id).where(
                    KnowledgeAttachment.item_id == KnowledgeItem.id,
                    KnowledgeAttachment.file_id == file_id,
                )),
            )).limit(1)) is not None


    def remove(self, username, item_id):
        with self.database.transaction() as session:
            item = session.get(KnowledgeItem, item_id, with_for_update=True)
            if item is None:
                raise ValueError('知识不存在')
            if item.created_by != username:
                raise PermissionError('只能删除自己发布的知识')
            attachments = session.scalars(select(KnowledgeAttachment).where(KnowledgeAttachment.item_id == item_id)).all()
            file_ids = {row.file_id for row in attachments}
            if item.file_id:
                file_ids.add(item.file_id)
            enqueue_knowledge_cleanup(session, item.collection_name, item_id)
            self._clear_knowledge_parents(session, item_id)
            for file_id in file_ids:
                used_elsewhere = session.scalar(select(KnowledgeItem.id).where(
                    KnowledgeItem.id != item_id, or_(KnowledgeItem.file_id == file_id,
                    exists(select(KnowledgeAttachment.item_id).where(
                        KnowledgeAttachment.item_id == KnowledgeItem.id, KnowledgeAttachment.file_id == file_id)))).limit(1))
                if not used_elsewhere:
                    self.files.delete_file(file_id, username, True, expected_source='knowledge')
            session.execute(delete(KnowledgeLike).where(KnowledgeLike.item_id == item_id))
            session.execute(delete(KnowledgeAttachment).where(KnowledgeAttachment.item_id == item_id))
            session.delete(item)
        wake_worker()

    def like(self, username, item_id):
        with self.database.transaction() as session:
            item = session.get(KnowledgeItem, item_id, with_for_update=True)
            if item is None:
                raise ValueError('知识不存在')
            if username == item.created_by:
                raise ValueError('不能给自己发布的知识点赞')
            liked = session.get(KnowledgeLike, (item_id, username))
            if liked:
                session.delete(liked)
                item.like_count = max(0, item.like_count - 1)
                item.heat = max(0, item.heat - 5)
                return False
            session.add(KnowledgeLike(item_id=item_id, username=username))
            item.like_count += 1
            item.heat += 5
            return True

    def search_page(self, query, category='all', username=None, offset=0):
        offset = max(0, min(1000, int(offset)))
        window = self.search(query, 11, category, username, offset=offset, paged=True)
        return window[:10], len(window) > 10

    def search(self, query, limit=20, category='all', username=None, *, offset=0, paged=False):
        started = perf_counter()
        checkpoint()
        query = str(query or '').strip()
        if not query or len(query) > 500:
            raise ValueError('请输入不超过 500 字的检索内容')
        try:
            limit = max(1, int(limit))
        except (TypeError, ValueError):
            limit = 20
        candidate_limit = offset + limit if paged else max(limit * 3, 20)
        if category == 'all':
            collections = [item['collection_name'] for item in CATEGORIES]
            with self.database.transaction() as session:
                legacy = session.scalars(select(KnowledgeItem.collection_name).where(
                    KnowledgeItem.collection_name.in_(LEGACY_COLLECTIONS)).distinct()).all()
            collections.extend(legacy)
        else:
            collections = [selected_category(category)['collection_name']]

        with self.database.transaction() as session:
            title_rows = session.execute(select(
                KnowledgeItem.id, KnowledgeItem.title,
            ).where(KnowledgeItem.collection_name.in_(collections))).all()
            literal_rows = session.execute(select(KnowledgeItem.id).where(or_(
                KnowledgeItem.title.contains(query, autoescape=True),
                KnowledgeItem.content.contains(query, autoescape=True)),
                KnowledgeItem.collection_name.in_(collections))
                .order_by(KnowledgeItem.created_at.desc()).limit(candidate_limit)).all()

        title_index = _InvertedIndex(
            [row.title for row in title_rows], [{} for _ in title_rows],
            [row.id for row in title_rows],
        )
        keywords = _extract_keywords(query)
        title_scores = title_index.bm25_score(keywords, _RAG_BM25_K1, _RAG_BM25_B)
        title_ranks = _rank_positions({title_index.ids[index]: score
                                       for index, score in title_scores.items()})

        published = published_knowledge_ids(self.database, collections)
        content_scores = {}
        vector_distances = {}
        for collection_name in collections:
            checkpoint()
            try:
                db = self.chroma_getter(collection_name)
                count = db.get_document_count()
            except Exception:
                logger.warning('知识库检索无法读取 collection: %s', collection_name, exc_info=True)
                continue
            if not count:
                continue

            checkpoint()
            try:
                index = _get_rag_index(db, collection_name)
                for doc_index, score in index.bm25_score(keywords, _RAG_BM25_K1, _RAG_BM25_B).items():
                    metadata = index.metadatas[doc_index] if doc_index < len(index.metadatas) else None
                    item_id = metadata.get('item_id') if isinstance(metadata, dict) else None
                    chunk_id = index.ids[doc_index] if doc_index < len(index.ids) else None
                    if is_published_knowledge_chunk(chunk_id, metadata, published[collection_name]):
                        content_scores[item_id] = max(content_scores.get(item_id, 0.0), score)
            except RetrievalStopped:
                raise
            except Exception:
                logger.warning('知识库 BM25 检索失败: %s', collection_name, exc_info=True)

            checkpoint()
            try:
                result = db.query_documents([query], min(candidate_limit, count))
                ids = (result.get('ids') or [[]])[0]
                metadatas = (result.get('metadatas') or [[]])[0]
                distances = (result.get('distances') or [[]])[0]
                for index, metadata in enumerate(metadatas):
                    item_id = metadata.get('item_id') if isinstance(metadata, dict) else None
                    chunk_id = ids[index] if index < len(ids) else None
                    if is_published_knowledge_chunk(chunk_id, metadata, published[collection_name]):
                        distance = float(distances[index]) if index < len(distances) else 1.0
                        vector_distances[item_id] = min(vector_distances.get(item_id, float('inf')), distance)
            except RetrievalStopped:
                raise
            except Exception:
                logger.warning('知识库向量检索失败: %s', collection_name, exc_info=True)

        checkpoint()
        content_ranks = _rank_positions(content_scores)
        fallback_ids = [row.id for row in literal_rows if row.id not in content_ranks]
        fallback_rank = len(content_ranks) + 1
        content_ranks.update({item_id: fallback_rank for item_id in fallback_ids})
        vector_ranks = _rank_positions(vector_distances, reverse=False)
        all_ids = set(title_ranks) | set(content_ranks) | set(vector_ranks)
        relevance_scores = {}
        for item_id in all_ids:
            score = 0.0
            if item_id in title_ranks:
                score += _KNOWLEDGE_TITLE_WEIGHT / (_RRF_K + title_ranks[item_id])
            if item_id in content_ranks:
                score += _KNOWLEDGE_CONTENT_WEIGHT / (_RRF_K + content_ranks[item_id])
            if item_id in vector_ranks:
                score += _KNOWLEDGE_VECTOR_WEIGHT / (_RRF_K + vector_ranks[item_id])
            relevance_scores[item_id] = score

        checkpoint()
        with self.database.transaction() as session:
            if not offset:
                search_day = date.today()
                insert_missing(session, KnowledgeSearchDaily, {'day': search_day, 'count': 0})
                session.execute(update(KnowledgeSearchDaily).where(KnowledgeSearchDaily.day == search_day).values(
                    count=KnowledgeSearchDaily.count + 1))
                insert_missing(session, KnowledgeQuery, {'query': query, 'count': 0})
                session.execute(update(KnowledgeQuery).where(KnowledgeQuery.query == query).values(
                    count=KnowledgeQuery.count + 1))
                if username:
                    insert_missing(session, KnowledgeSearchHistory,
                        {'username': username, 'query': query, 'searched_at': datetime.now()})
                    session.execute(update(KnowledgeSearchHistory).where(
                        KnowledgeSearchHistory.username == username,
                        KnowledgeSearchHistory.query == query).values(searched_at=datetime.now()))
                    old_queries = list(session.scalars(select(KnowledgeSearchHistory.query).where(
                        KnowledgeSearchHistory.username == username).order_by(
                        KnowledgeSearchHistory.searched_at.desc()).offset(10)))
                    if old_queries:
                        session.execute(delete(KnowledgeSearchHistory).where(
                            KnowledgeSearchHistory.username == username,
                            KnowledgeSearchHistory.query.in_(old_queries)))
            candidates = session.scalars(select(KnowledgeItem).where(
                KnowledgeItem.id.in_(all_ids), KnowledgeItem.collection_name.in_(collections),
            )).all() if all_ids else []
            ordered = sorted(candidates, key=lambda item: (
                -relevance_scores[item.id], 0 if paged else -item.heat, item.title.casefold(), item.id,
            ))[offset:offset + limit]
            for item in ordered[:10] if paged else ordered:
                session.execute(update(KnowledgeItem).where(KnowledgeItem.id == item.id).values(
                    search_count=KnowledgeItem.search_count + 1, heat=KnowledgeItem.heat + 1))
            results = _summaries(session, ordered, username)
        logger.info("rag stage=search_result entry=knowledge trace_id=%s collections=%d title_hits=%d "
                    "bm25_hits=%d vector_hits=%d hits=%d elapsed_ms=%.1f", trace_id(), len(collections),
                    len(title_ranks), len(content_scores), len(vector_distances), len(results),
                    (perf_counter() - started) * 1000)
        return results

    def claim_next(self):
        token = uuid.uuid4().hex
        stale = datetime.now() - timedelta(minutes=30)
        with self.database.transaction() as session:
            item = session.execute(select(KnowledgeItem).where(or_(
                KnowledgeItem.status == 'queued',
                (KnowledgeItem.status == 'processing') & (KnowledgeItem.claimed_at < stale),
            )).order_by(KnowledgeItem.created_at).with_for_update().limit(1)).scalar_one_or_none()
            if item is None:
                return None
            item.status, item.claim_id, item.claimed_at = 'processing', token, datetime.now()
            attachments = session.scalars(select(KnowledgeAttachment).where(
                KnowledgeAttachment.item_id == item.id).order_by(KnowledgeAttachment.position)).all()
            file_ids = [row.file_id for row in attachments] or ([item.file_id] if item.file_id else [])
            return item.id, token, file_ids, item.content, item.collection_name, item.title, bool(item.ocr_images)

    def process_next(self):
        claim = self.claim_next()
        if claim is None:
            return False
        item_id, token, file_ids, content, collection_name, title, ocr_images = claim
        started = perf_counter()
        logger.info("rag stage=ingest_start entry=knowledge item_id=%s attachments=%d ocr_enabled=%s",
                    item_id, len(file_ids), ocr_images)
        try:
            parts = [content] if content else []
            records = split_records(content) if content else []
            extraction_errors = []
            archive_count = 0
            for file_id in file_ids:
                try:
                    parse_started = perf_counter()
                    metadata = self.files.get_file(file_id)
                    if not metadata:
                        raise ValueError('原文件不存在')
                    data = self.files.read_bytes(file_id)
                    validate_upload(metadata['original_name'], data, allow_archive=True)
                    if is_archive_upload(metadata['original_name'], data):
                        archive_count += 1
                        logger.info("rag stage=parse entry=knowledge item_id=%s file_id=%s status=archive_only",
                                    item_id, file_id)
                        continue
                    attachment_records = []
                    extracted = extract_chat_text(
                        metadata['original_name'], data, bounded=True,
                        ocr_images=ocr_images, records_out=attachment_records,
                    )
                    if extracted:
                        parts.append(extracted)
                        check_text('\n\n'.join(parts))
                        if not attachment_records:
                            attachment_records = split_records(extracted)
                        records.extend({
                            'document': record['document'],
                            'metadata': {
                                **(record.get('metadata') or {}),
                                'file_id': file_id, 'source_file': metadata['original_name'],
                            },
                        } for record in attachment_records if record.get('document'))
                    logger.info("rag stage=parse entry=knowledge item_id=%s file_id=%s status=%s "
                                "records=%d elapsed_ms=%.1f", item_id, file_id, "ok" if extracted else "empty",
                                len(attachment_records), (perf_counter() - parse_started) * 1000)
                except IngestionLimitError:
                    raise
                except Exception as exc:
                    extraction_errors.append(str(exc))
                    logger.warning('知识附件解析失败: item_id=%s file_id=%s', item_id, file_id, exc_info=True)
            content = '\n\n'.join(parts)
            check_text(content)
            if not content and file_ids and archive_count == len(file_ids):
                with self.database.transaction() as session:
                    item = session.get(KnowledgeItem, item_id, with_for_update=True)
                    if item and item.claim_id == token:
                        item.status, item.error = 'saved', '压缩包已保存，内部文件未建立向量索引'
                        item.claim_id, item.claimed_at = None, None
                return True
            if not content and extraction_errors:
                raise ValueError('; '.join(extraction_errors))
            db = self.chroma_getter(collection_name)
            prepared = fit_prepared_records_to_token_limit(
                records,
                db.count_embedding_tokens, db.embedding_token_limit, 80)
            chunks = [record['document'] for record in prepared]
            if not chunks:
                raise ValueError('未提取到可检索文本')
            prepared, parents = prepare_knowledge_parents(prepared)
            strategies, warnings, token_parts = chunk_diagnostics(prepared)
            logger.info("rag stage=chunk entry=knowledge item_id=%s chunks=%d strategies=%s "
                        "warnings=%d token_parts=%d parents=%d | %s", item_id, len(prepared), strategies,
                        warnings, token_parts, len(parents),
                        describe_chunking(strategies, warnings, token_parts, len(parents)))
            published = False
            with self.database.transaction() as session:
                item = session.get(KnowledgeItem, item_id, with_for_update=True)
                if item and item.claim_id == token and item.collection_name == collection_name:
                    fingerprint = write_knowledge_chunks(db, item_id, prepared, {
                        'collection_name': collection_name, 'title': title,
                    })
                    self._clear_knowledge_parents(session, item_id)
                    save_current_fingerprint(session, item_id, fingerprint)
                    save_knowledge_parents(session, item_id, CURRENT_PARENT, parents)
                    item.status, item.error, item.content = 'ready', ('部分附件解析失败' if extraction_errors else ''), content[:MAX_EXTRACTED_CONTENT_LENGTH]
                    item.claim_id, item.claimed_at = None, None
                    published = True
            logger.info("rag stage=publish entry=knowledge item_id=%s status=%s chunks=%d parse_errors=%d elapsed_ms=%.1f",
                        item_id, "ready" if published else "claim_lost", len(prepared),
                        len(extraction_errors), (perf_counter() - started) * 1000)
        except Exception as exc:
            logger.exception('知识解析失败: item_id=%s', item_id)
            self._mark_index_failed(item_id, token, str(exc))
        return True


_worker = None
_worker_lock = threading.Lock()
_wake = threading.Event()
_stop = threading.Event()


def wake_worker():
    _wake.set()


def _worker_loop():
    while not _stop.is_set():
        try:
            service = KnowledgeBaseService()
            cleaned = process_knowledge_cleanup(service.database, service.chroma_getter)
            if service.process_next() or cleaned:
                continue
        except Exception:
            logger.exception('知识后台任务轮询失败')
        _wake.wait(5)
        _wake.clear()


def start_worker():
    global _worker
    with _worker_lock:
        if _worker and _worker.is_alive():
            return
        KnowledgeBaseService().ensure_collections()
        _stop.clear()
        _worker = threading.Thread(target=_worker_loop, name='knowledge-base-worker', daemon=True)
        _worker.start()


def stop_worker():
    global _worker
    _stop.set()
    _wake.set()
    if _worker:
        _worker.join(timeout=10)
        _worker = None

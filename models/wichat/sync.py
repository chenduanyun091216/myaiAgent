"""Durable, commit-ordered invalidations; the original chat tables remain authoritative."""
import functools
import inspect
import json
import logging
import os
import queue
import threading
import time

from sqlalchemy import select, update, delete, func
from models.storage.expressions import date_offset
from client.orm_client import ORMClient
from models.storage.database import insert_missing
from models.wichat.entities import ChatSyncClock, ChatSyncEvent, ChatMember, ChatMessage
from models.manager.entities import User

logger = logging.getLogger(__name__)
CHANNEL = 'myai:wichat:changes'
_notification_failure_lock = threading.Lock()
_notification_failure_counts = {'publish_failed': 0, 'queue_full': 0}
_notification_failure_last_log = 0.0


def _record_notification_failure(kind):
    global _notification_failure_last_log
    with _notification_failure_lock:
        _notification_failure_counts[kind] += 1
        now = time.monotonic()
        if _notification_failure_last_log and now - _notification_failure_last_log < 60:
            return
        counts = dict(_notification_failure_counts)
        _notification_failure_counts.update(publish_failed=0, queue_full=0)
        _notification_failure_last_log = now
    logger.warning('WiChat realtime notification failures in the last interval: publish_failed=%d queue_full=%d; durable sync remains available',
                   counts['publish_failed'], counts['queue_full'])


def enabled():
    return os.environ.get('WICHAT_EVENT_SYNC', '1') == '1'


def current_cursor(db):
    rows = db.execute_query(select(ChatSyncClock.revision).where(ChatSyncClock.id == 1))
    return int(rows[0]['revision']) if rows else 0


def changes(db, username, cursor, limit=100):
    clock = db.execute_query(select(ChatSyncClock.revision, ChatSyncClock.floor).where(ChatSyncClock.id == 1))
    head = int(clock[0]['revision']) if clock else 0
    floor = int(clock[0]['floor']) if clock else 0
    if cursor < 0 or cursor < floor or cursor > head:
        return {'reset': True, 'cursor': str(head), 'events': [], 'has_more': False}
    rows = db.execute_query(select(ChatSyncEvent.revision, ChatSyncEvent.kind,
                                  ChatSyncEvent.conversation_id, ChatSyncEvent.message_ids)
                            .where(ChatSyncEvent.username == username, ChatSyncEvent.revision > cursor, ChatSyncEvent.revision <= head)
                            .order_by(ChatSyncEvent.revision).limit(limit + 1))
    # Cleanup can run between the two read transactions. Never acknowledge a gap.
    latest = db.execute_query(select(ChatSyncClock.floor).where(ChatSyncClock.id == 1))
    if latest and cursor < int(latest[0]['floor']):
        return {'reset': True, 'cursor': str(current_cursor(db)), 'events': [], 'has_more': False}
    more = len(rows) > limit
    rows = rows[:limit]
    for row in rows:
        row['message_ids'] = json.loads(row['message_ids'])
        row['revision'] = str(row['revision'])
    return {'reset': False, 'events': rows, 'has_more': more,
            'cursor': rows[-1]['revision'] if more else str(head)}


def _members(session, cid):
    return set(session.scalars(select(ChatMember.username).where(ChatMember.conversation_id == cid))) if cid else set()


def lock_sync_clock(session):
    # Serialize membership, message and account changes in commit order.
    insert_missing(session, ChatSyncClock, {'id': 1, 'revision': 0})
    lock_started = time.perf_counter()
    session.execute(select(ChatSyncClock.revision).where(ChatSyncClock.id == 1).with_for_update()).scalar_one()
    lock_wait_ms = (time.perf_counter() - lock_started) * 1000
    if lock_wait_ms >= 500:
        logger.warning('WiChat sync clock lock wait ms=%.1f', lock_wait_ms)


def record_sync_event(session, recipients, kind, cid='', ids=()):
    if not recipients:
        return
    clock = session.execute(select(ChatSyncClock.revision).where(ChatSyncClock.id == 1).with_for_update()).scalar_one()
    revision = clock + 1
    session.execute(update(ChatSyncClock).where(ChatSyncClock.id == 1).values(revision=revision))
    for recipient in recipients:
        session.add(ChatSyncEvent(revision=revision, username=recipient, kind=kind,
                                  conversation_id=cid, message_ids=json.dumps(ids)))
    session.flush()


def journal(kind, personal=False):
    """Serialize journaled mutations before they write, including nested service calls."""
    def decorate(fn):
        signature = inspect.signature(fn)
        @functools.wraps(fn)
        def wrapped(self, *args, **kwargs):
            if not isinstance(self.db, ORMClient):
                return fn(self, *args, **kwargs)
            values = signature.bind(self, *args, **kwargs).arguments
            cid = values.get('conversation_id', values.get('cid', ''))
            username = values.get('username', '')
            ids = values.get('message_ids', [])
            recipients = set()
            nested = getattr(self.db._local, 'session', None) is not None
            with self.db.transaction():
                session = self.db._local.session
                lock_sync_clock(session)
                if not enabled():
                    return fn(self, *args, **kwargs)
                recipients = {username} if personal else _members(session, cid)
                result = fn(self, *args, **kwargs)
                if kind == 'read' and not result:
                    return result
                if kind in ('direct', 'create_group'):
                    cid = result
                if kind == 'recall':
                    if not result['changed']:
                        return result
                    ids = [values['message_id']]
                if kind in ('generation_start', 'generation_end'):
                    if not result:
                        return result
                    ids = [values['message_id']]
                if kind == 'send':
                    ids = [result]
                if kind == 'avatar':
                    recipients = set(session.scalars(select(User.username).where(User.status == 'approved')))
                if kind == 'attachment':
                    cids = session.scalars(select(ChatMessage.conversation_id).where(ChatMessage.attachment_id == values['file_id']))
                    for conversation in cids:
                        recipients.update(_members(session, conversation))
                if not personal:
                    recipients.update(_members(session, cid))
                if kind == 'forward':
                    recipients.update(values.get('usernames') or ())
                    for target in values['conversation_ids']:
                        recipients.update(_members(session, target))
                    recipients.add(username)
                else:
                    record_sync_event(session, recipients, kind, cid or '', ids)
            if not nested:
                committed = getattr(self.db, 'notify_committed', None)
                if committed is not None:
                    committed(recipients)
                else:
                    notify(recipients)
            return result
        return wrapped
    return decorate


def cleanup_events(db):
    """Trim only replay events, never chat history; stale cursors explicitly reset."""
    if not enabled():
        return 0
    with db.transaction():
        session = db._local.session
        clock = session.execute(select(ChatSyncClock).where(ChatSyncClock.id == 1).with_for_update()).scalar_one_or_none()
        if clock is None:
            return 0
        cutoff = date_offset(func.current_timestamp(), -7, 'DAY')
        floor = session.scalar(select(func.max(ChatSyncEvent.revision)).where(ChatSyncEvent.created_at < cutoff))
        if floor is None:
            return 0
        removed = session.execute(delete(ChatSyncEvent).where(ChatSyncEvent.revision <= floor)).rowcount
        clock.floor = max(clock.floor, floor)
        return removed


_notifications = queue.Queue(maxsize=256)
_publisher = None
_publisher_lock = threading.Lock()


def _publish_loop():
    from client.redis_client import get_redis
    while True:
        recipients = _notifications.get()
        try:
            get_redis().publish(CHANNEL, json.dumps(sorted(recipients)))
        except Exception:
            _record_notification_failure('publish_failed')
        finally:
            _notifications.task_done()


def notify(recipients):
    """Never let an unavailable broker delay an already committed chat write."""
    global _publisher
    if not recipients:
        return
    with _publisher_lock:
        if _publisher is None or not _publisher.is_alive():
            _publisher = threading.Thread(target=_publish_loop, name='wichat-publisher', daemon=True)
            _publisher.start()
    try:
        _notifications.put_nowait(set(recipients))
    except queue.Full:
        # Bounded wakeup queue: persisted events are picked up by reconciliation.
        _record_notification_failure('queue_full')


async def acurrent_cursor(db):
    rows = await db.execute_query(select(ChatSyncClock.revision).where(ChatSyncClock.id == 1))
    return int(rows[0]['revision']) if rows else 0


async def achanges(db, username, cursor, limit=100):
    clock = await db.execute_query(select(ChatSyncClock.revision, ChatSyncClock.floor).where(ChatSyncClock.id == 1))
    head = int(clock[0]['revision']) if clock else 0
    floor = int(clock[0]['floor']) if clock else 0
    if cursor < 0 or cursor < floor or cursor > head:
        return {'reset': True, 'cursor': str(head), 'events': [], 'has_more': False}
    rows = await db.execute_query(select(ChatSyncEvent.revision, ChatSyncEvent.kind, ChatSyncEvent.conversation_id, ChatSyncEvent.message_ids).where(ChatSyncEvent.username == username, ChatSyncEvent.revision > cursor, ChatSyncEvent.revision <= head).order_by(ChatSyncEvent.revision).limit(limit + 1))
    latest = await db.execute_query(select(ChatSyncClock.floor).where(ChatSyncClock.id == 1))
    if latest and cursor < int(latest[0]['floor']):
        return {'reset': True, 'cursor': str(await acurrent_cursor(db)), 'events': [], 'has_more': False}
    more = len(rows) > limit
    rows = rows[:limit]
    for row in rows:
        row['message_ids'] = json.loads(row['message_ids'])
        row['revision'] = str(row['revision'])
    return {'reset': False, 'events': rows, 'has_more': more, 'cursor': rows[-1]['revision'] if more else str(head)}

"""Per-group controls and scheduled robot posts."""
import logging
from datetime import datetime, time, timedelta
from uuid import uuid4

from sqlalchemy import func, or_, select, update

from models.manager.config import get_app_config, group_abao_options
from models.storage.database import insert_missing
from models.wichat.abao import ABAO_USERNAME
from models.wichat.birthday import SHANGHAI
from models.wichat.entities import AbaoGroupDaily, AbaoGroupSettings, ChatConversation, ChatMember, ChatMessage
from models.wichat.sync import enabled, lock_sync_clock, notify


logger = logging.getLogger(__name__)


def automation_enabled(row):
    return bool(row and (row.auto_answer or row.offwork_reminder))


def automation_enabled_clause():
    return or_(AbaoGroupSettings.auto_answer == 1, AbaoGroupSettings.offwork_reminder == 1)


def group_policy():
    return group_abao_options(get_app_config().get('abao_group') or {})


def offwork_due(policy, now):
    clock = policy['offwork_time']
    if not clock or now.weekday() >= 5:
        return None
    due = datetime.combine(now.date(), time.fromisoformat(clock), tzinfo=now.tzinfo)
    if now < due or now >= due + timedelta(minutes=30):
        return None
    if clock == '18:00':
        return due if now < due + timedelta(minutes=1) else None
    closing = time(12) if due.hour < 12 else time(18)
    return due if now.time() < closing else None


def ensure_group_abao(chat, session, cid):
    chat.ensure_abao_identity()
    insert_missing(session, ChatMember, {
        'conversation_id': cid, 'username': ABAO_USERNAME,
        'joined_after': session.scalar(select(func.coalesce(func.max(ChatMessage.id), 0)).where(
            ChatMessage.conversation_id == cid)),
        'last_read': 0, 'is_hidden': 0, 'is_pinned': 0, 'sort_order': 0, 'conversation_remark': '',
    })


def group_settings(chat, cid, actor, changes=None):
    with chat.db.transaction():
        session = chat.db._local.session
        if changes is not None:
            lock_sync_clock(session)
        group = session.get(ChatConversation, cid)
        if not group or group.kind != 'group':
            raise ValueError('讨论组不存在')
        username = actor['username']
        if not session.get(ChatMember, (cid, username)):
            raise PermissionError('无权访问该讨论组')
        can_manage = group.created_by == username or bool(actor.get('is_admin'))
        row = session.get(AbaoGroupSettings, cid)
        if changes is not None:
            if not isinstance(changes, dict) or changes.keys() != {'enabled'} or type(changes['enabled']) is not bool:
                raise ValueError('只能设置是否启用自动 A宝')
            if group.dissolved_at or not can_manage:
                raise PermissionError('无权修改这项讨论组设置')
            active = changes['enabled']
            if row is None:
                row = AbaoGroupSettings(conversation_id=cid)
                session.add(row)
            if active and not automation_enabled(row):
                row.answer_enabled_at = session.scalar(select(func.current_timestamp()))
            if not active:
                row.answer_enabled_at = None
                session.execute(update(AbaoGroupDaily).where(
                    AbaoGroupDaily.conversation_id == cid, AbaoGroupDaily.reminder_status == 'sending',
                ).values(reminder_status='skipped', reminder_claim_token=None, reminder_claimed_until=None))
            row.auto_answer = row.offwork_reminder = int(active)
            row.updated_by = username
            if active:
                ensure_group_abao(chat, session, cid)
        return {'settings': {'enabled': automation_enabled(row)},
                'can_manage': can_manage and not group.dissolved_at}


def run_scheduled_group_posts(chat):
    now = datetime.now(SHANGHAI)
    if offwork_due(group_policy(), now) is None:
        return
    with chat.db.transaction():
        session = chat.db._local.session
        groups = session.scalars(select(AbaoGroupSettings.conversation_id).join(
            ChatConversation, ChatConversation.id == AbaoGroupSettings.conversation_id
        ).where(automation_enabled_clause(), ChatConversation.dissolved_at.is_(None))).all()
    for cid in groups:
        try:
            send_scheduled_group_post(chat, cid, now)
        except Exception:
            logger.exception('A宝讨论组投递失败：conversation_id=%s', cid)


def claim_offwork_reminder(chat, cid, due):
    business_date = due.date()
    planned_at = due.replace(tzinfo=None)
    with chat.db.transaction():
        session = chat.db._local.session
        lock_sync_clock(session)
        settings = session.get(AbaoGroupSettings, cid)
        group = session.get(ChatConversation, cid)
        if not automation_enabled(settings) or not group or group.dissolved_at:
            return None
        daily = session.get(AbaoGroupDaily, (cid, business_date))
        now = session.scalar(select(func.current_timestamp()))
        if daily and (daily.reminder_sent or daily.reminder_status == 'skipped'):
            return None
        if daily and daily.reminder_planned_at == planned_at and (
                daily.reminder_attempts >= 8 or (daily.reminder_claimed_until and daily.reminder_claimed_until > now)):
            return None
        if daily is None:
            daily = AbaoGroupDaily(conversation_id=cid, business_date=business_date, reminder_attempts=0)
            session.add(daily)
        if daily.reminder_planned_at != planned_at:
            daily.reminder_planned_at = planned_at
            daily.reminder_attempts = 0
        daily.reminder_status = 'sending'
        daily.reminder_attempts += 1
        daily.reminder_claimed_until = now + timedelta(seconds=45)
        daily.reminder_claim_token = uuid4().hex
        return daily.reminder_claim_token


def send_scheduled_group_post(chat, cid, now):
    policy = group_policy()
    due = offwork_due(policy, now)
    if due is None:
        return
    date = due.date()
    claim = claim_offwork_reminder(chat, cid, due)
    if claim is None:
        return
    policy = group_policy()
    if offwork_due(policy, now) != due:
        return
    with chat.db.transaction():
        session = chat.db._local.session
        lock_sync_clock(session)
        settings = session.get(AbaoGroupSettings, cid)
        group = session.get(ChatConversation, cid)
        daily = session.get(AbaoGroupDaily, (cid, date))
        if (not automation_enabled(settings) or not group or group.dissolved_at
                or not session.get(ChatMember, (cid, ABAO_USERNAME))
                or daily is None or daily.reminder_claim_token != claim):
            return
        body = '下班前记得打卡。'
        chat.send(cid, ABAO_USERNAME, body, f'abao_offwork-{date:%Y%m%d}', kind='abao_offwork')
        daily.reminder_sent = 1
        daily.reminder_status = 'delivered'
        daily.reminder_claim_token = None
        daily.reminder_claimed_until = None
        recipients = session.scalars(select(ChatMember.username).where(ChatMember.conversation_id == cid)).all()
    if enabled():
        notify(recipients)

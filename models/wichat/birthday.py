"""Schedule and deliver private birthday greetings in Shanghai business time."""
import logging
import os
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import extract, func, select, update

from models.manager.entities import User, UserExtend
from models.wichat.abao import ABAO_USERNAME
from models.wichat.entities import AbaoOutbox
from models.wichat.sync import enabled, lock_sync_clock, notify


logger = logging.getLogger(__name__)
SHANGHAI = ZoneInfo('Asia/Shanghai')


def birthday_window():
    now = datetime.now(SHANGHAI)
    if os.getenv('MYAI_BIRTHDAY_ENABLED') == '1' and now.hour >= 9:
        return now.date()
    return None


def schedule_birthdays(service):
    business_date = birthday_window()
    if business_date is None:
        return
    with service.database.transaction() as session:
        employees = session.execute(select(User.id, User.username).join(
            UserExtend, UserExtend.user_id == User.id
        ).where(
            User.status == 'approved', User.username != ABAO_USERNAME,
            UserExtend.birthday_enabled == 1,
            extract('month', UserExtend.birth_date) == business_date.month,
            extract('day', UserExtend.birth_date) == business_date.day,
        ))
        for user_id, username in employees.all():
            service.enqueue_in_session(session, f'birthday:{user_id}:{business_date}', username, 'birthday', {
                'user_id': user_id, 'business_date': business_date.isoformat(), 'template_version': 1,
            })


def deliver_birthday(chat, job, payload):
    business_date = date.fromisoformat(payload['business_date'])
    recipients = set()
    with chat.db.transaction():
        session = chat.db._local.session
        lock_sync_clock(session)
        row = session.get(AbaoOutbox, job['id'], with_for_update=True)
        if row is None or row.status != 'sending' or row.attempts != job['attempts']:
            return
        user_id = payload['user_id']
        employee = session.get(User, user_id, with_for_update=True)
        details = session.get(UserExtend, user_id, with_for_update=True)
        birthday = details.birth_date if details and details.birthday_enabled else None
        if (birthday_window() != business_date or not employee or employee.status != 'approved'
                or employee.username == ABAO_USERNAME or not birthday
                or (birthday.month, birthday.day) != (business_date.month, business_date.day)):
            row.status = 'skipped'
        else:
            conversation_id = chat.ensure_abao_conversation(employee.username)
            client_id = f'abao-birthday-{user_id}-{business_date:%Y%m%d}'
            if not chat.find_message_by_client_id(conversation_id, ABAO_USERNAME, client_id):
                chat.send(conversation_id, ABAO_USERNAME, '生日快乐，祝你今天开心！', client_id)
            row.status = 'delivered'
            row.delivered_at = datetime.now().replace(microsecond=0)
            recipients.add(employee.username)
        row.claimed_until = None
    if recipients and enabled():
        notify(recipients)

def birthday_operations(database, *, retry=False):
    business_date = datetime.now(SHANGHAI).date()
    conditions = (AbaoOutbox.event_type == 'birthday',
                  AbaoOutbox.event_key.like(f'birthday:%:{business_date.isoformat()}'))
    with database.transaction() as session:
        if retry:
            if birthday_window() != business_date:
                raise ValueError('仅在生日任务开启且当天 09:00 至午夜之间可重试')
            changed = session.execute(update(AbaoOutbox).where(
                *conditions, AbaoOutbox.status == 'failed',
            ).values(status='pending', attempts=0, claimed_until=None)).rowcount
        counts = dict(session.execute(select(AbaoOutbox.status, func.count()).where(
            *conditions,
        ).group_by(AbaoOutbox.status)).all())
    if retry:
        logger.info('管理员重试生日私聊任务：日期=%s 数量=%s', business_date, changed)
    return {
        'date': business_date.isoformat(), 'delivered': counts.get('delivered', 0),
        'failed': counts.get('failed', 0), 'skipped': counts.get('skipped', 0),
        'backlog': counts.get('pending', 0) + counts.get('sending', 0),
        'can_retry': birthday_window() == business_date and counts.get('failed', 0) > 0,
        'retried': changed if retry else 0,
    }

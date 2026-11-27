"""Account-scoped announcement receipts and WiChat unread snapshots."""
from sqlalchemy import and_, exists, func, or_, select

from client.orm_client import missing_insert
from models.wichat.announcements import announcement_expiry
from models.manager.entities import ManagerRole, User
from models.wichat.entities import AbaoAnnouncement, AbaoAnnouncementAudience, AbaoAnnouncementRead
from models.wichat.service import ChatMember_table_me, ChatMessage_table_x


def announcement_detail_path(path):
    if path and path.startswith('/myai/manager/') and not any(ord(char) < 33 or char == '\\' for char in path):
        return path
    return None


def _visible_announcements(username):
    announcement = AbaoAnnouncement.__table__
    now = func.current_timestamp()
    return select(announcement).where(
        or_(
            announcement.c.audience.in_(('all', f'user:{username}')),
            exists(select(AbaoAnnouncementAudience.role_id).join(
                ManagerRole, ManagerRole.id == AbaoAnnouncementAudience.role_id,
            ).join(
                User, or_(
                    User.role_id == ManagerRole.id,
                    and_(User.role_id.is_(None), User.is_admin == 1, ManagerRole.kind == 'system'),
                ),
            ).where(AbaoAnnouncementAudience.announcement_id == announcement.c.id, User.username == username,
                    User.status == 'approved')),
        ),
        announcement.c.published_at <= now,
        announcement_expiry(announcement) > now,
        announcement.c.withdrawn_at.is_(None),
    )


def query_inbox(chat, username, offset, limit):
    db = chat.db
    announcement = AbaoAnnouncement.__table__.c
    receipt = AbaoAnnouncementRead.__table__.c
    member = ChatMember_table_me.c
    with db.transaction():
        unread_announcements = _visible_announcements(username).where(
            ~exists(select(receipt.announcement_id).where(
                receipt.user_id == username, receipt.announcement_id == announcement.id,
            )),
        )
        announcement_count = db.execute_query(select(func.count().label('total')).select_from(unread_announcements.subquery()))[0]['total']
        announcements = db.execute_query(
            unread_announcements.order_by(announcement.published_at.desc(), announcement.id.desc()).offset(offset).limit(limit)
        )
        for row in announcements:
            row['published_at'] = row['published_at'].isoformat()
            if row['expires_at'] is not None:
                row['expires_at'] = row['expires_at'].isoformat()
            row['detail_path'] = announcement_detail_path(row['detail_path'])

        unread = chat.unread_messages()
        message = ChatMessage_table_x.c
        scheduler = chat.scheduler_alert(message, username)
        summaries = select(
            member.conversation_id,
            unread.with_only_columns(func.count()).scalar_subquery().label('unread'),
            unread.with_only_columns(func.max(message.id)).scalar_subquery().label('through_message_id'),
            unread.where(scheduler).with_only_columns(func.count()).scalar_subquery().label('alert_count'),
            unread.where(scheduler).with_only_columns(func.max(message.id)).scalar_subquery().label('alert_through'),
            unread.where(~scheduler).with_only_columns(func.max(message.id)).scalar_subquery().label('chat_through'),
        ).where(member.username == username, member.is_hidden == 0).subquery()
        active = select(summaries).where(summaries.c.unread > 0)
        totals = db.execute_query(select(func.coalesce(func.sum(summaries.c.unread), 0).label('unread'),
                                         func.count().label('conversations')).where(summaries.c.unread > 0))[0]
        messages = db.execute_query(active.order_by(summaries.c.through_message_id.desc()).offset(offset).limit(limit))
        if messages:
            ids = [row['conversation_id'] for row in messages]
            titles = {row['id']: row['title'] for row in chat.conversations(username) if row['id'] in ids}
            for row in messages:
                row['title'] = titles.get(row['conversation_id']) or 'WiChat 会话'
    chats, alerts = [], []
    for row in messages:
        common = {key: row[key] for key in ('conversation_id', 'title')}
        if row['chat_through']:
            chats.append({**common, 'category': 'chat', 'unread': row['unread'] - row['alert_count'], 'through_message_id': row['chat_through']})
        if row['alert_through']:
            alerts.append({**common, 'category': 'alert', 'unread': row['alert_count'], 'through_message_id': row['alert_through']})
    return {
        'announcements': announcements, 'messages': chats, 'scheduler_alerts': alerts,
        'announcement_unread': announcement_count, 'message_unread': int(totals['unread']),
        'next_offset': offset + limit if offset + limit < max(announcement_count, totals['conversations']) else None,
    }


def read_announcement(chat, username, announcement_id):
    table = AbaoAnnouncementRead.__table__
    with chat.db.transaction():
        visible = chat.db.execute_query(
            _visible_announcements(username).where(AbaoAnnouncement.id == announcement_id).with_for_update()
        )
        if not visible:
            return False
        chat.db.execute_update(missing_insert(table).values(user_id=username, announcement_id=announcement_id))
    return True


def read_inbox(chat, username, announcement_ids, conversations):
    announcements = [{'id': value, 'success': read_announcement(chat, username, value)} for value in announcement_ids]
    messages = []
    for item in conversations:
        cid, boundary = item['conversation_id'], item['through_message_id']
        try:
            chat.mark_inbox_read(cid, username, boundary, item.get('category'))
            success = True
        except PermissionError:
            success = False
        messages.append({**item, 'success': success})
    return {'announcement_results': announcements, 'message_results': messages, **query_inbox(chat, username, 0, 20)}

"""Restricted publication of formatted, role-targeted announcements."""
import re
from html import escape
from html.parser import HTMLParser
from uuid import uuid4

from sqlalchemy import delete, func, insert, select, update

from models.manager.entities import ManagerRole
from models.storage.expressions import date_offset
from models.wichat.entities import AbaoAnnouncement, AbaoAnnouncementAudience, AbaoAnnouncementRead

FORMATTING = frozenset({'p', 'div', 'br', 'strong', 'b', 'em', 'i', 'u', 'ul', 'ol', 'li', 'blockquote', 'span', 's', 'strike', 'del', 'h1', 'h2', 'h3'})

FORMAT_CLASSES = frozenset({
    'ql-font-serif', 'ql-font-monospace', 'ql-size-small', 'ql-size-large', 'ql-size-huge',
    'ql-align-center', 'ql-align-right', 'ql-align-justify',
})
COLOR = re.compile(r'#[0-9a-f]{3}(?:[0-9a-f]{3})?|rgb\(\s*[0-9]{1,3}\s*,\s*[0-9]{1,3}\s*,\s*[0-9]{1,3}\s*\)', re.IGNORECASE)


def _format_attributes(attrs):
    safe = []
    for name, value in attrs:
        if not value:
            continue
        if name == 'class':
            classes = ' '.join(token for token in value.split() if token in FORMAT_CLASSES)
            if classes:
                safe.append(f' class="{classes}"')
        if name == 'style':
            declarations = []
            for item in value.split(';'):
                key, _, color = item.partition(':')
                if key.strip() in ('color', 'background-color') and COLOR.fullmatch(color.strip()):
                    declarations.append(f'{key.strip()}:{color.strip()}')
            if declarations:
                safe.append(' style="' + ';'.join(declarations) + '"')
    return ''.join(safe)


class _AnnouncementHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.text = []
        self.open_tags = []

    def handle_starttag(self, tag, attrs):
        if tag in FORMATTING:
            self.parts.append(f'<{tag}{_format_attributes(attrs)}>')
            if tag != 'br':
                self.open_tags.append(tag)

    def handle_endtag(self, tag):
        if tag in self.open_tags:
            while self.open_tags:
                current = self.open_tags.pop()
                self.parts.append(f'</{current}>')
                if current == tag:
                    break

    def handle_data(self, data):
        self.parts.append(escape(data))
        self.text.append(data)


def announcement_expiry(announcement):
    return func.coalesce(announcement.c.expires_at, date_offset(announcement.c.published_at, 30, 'DAY'))


def publish_announcement(chat, username, title, rich_body, role_ids, duration_days=30):
    if type(duration_days) is not int or not 1 <= duration_days <= 365:
        raise ValueError('生效时长须为1至365天的整数')
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 200:
        raise ValueError('请输入1至200字的公告标题')
    if not isinstance(rich_body, str) or not 1 <= len(rich_body) <= 12000:
        raise ValueError('请输入公告正文，正文格式与内容合计最多12000字符')
    if not isinstance(role_ids, list) or not 1 <= len(role_ids) <= 50 or any(
        type(value) is not int or not 0 < value < 2**31 for value in role_ids
    ):
        raise ValueError('请选择有效的接收角色')
    parser = _AnnouncementHTML()
    parser.feed(rich_body)
    parser.close()
    text = ' '.join(' '.join(parser.text).split())
    if not text:
        raise ValueError('请输入公告正文')
    for tag in reversed(parser.open_tags):
        parser.parts.append(f'</{tag}>')
    body = ''.join(parser.parts)
    if len(body.encode('utf-8')) > 60000:
        raise ValueError('公告正文过长')
    announcement_id = uuid4().hex
    roles = set(role_ids)
    with chat.db.transaction():
        found = chat.db.execute_query(select(ManagerRole.id, ManagerRole.name).where(ManagerRole.id.in_(roles)).with_for_update())
        if len(found) != len(roles):
            raise ValueError('接收角色已变更，请刷新后重新选择')
        chat.db.execute_update(insert(AbaoAnnouncement).values(
            id=announcement_id, version=announcement_id, title=title.strip(), summary=text[:400],
            rich_body=body, published_by=username, audience='roles', published_at=func.current_timestamp(),
            expires_at=date_offset(func.current_timestamp(), duration_days, 'DAY'),
        ))
        for role in found:
            chat.db.execute_update(insert(AbaoAnnouncementAudience).values(
                announcement_id=announcement_id, role_id=role['id'], role_name=role['name'],
            ))
    return {'id': announcement_id}


def announcement_history(chat, offset, limit):
    announcement = AbaoAnnouncement
    audience = AbaoAnnouncementAudience
    with chat.db.transaction():
        roles = chat.db.execute_query(select(ManagerRole.id, ManagerRole.name).order_by(ManagerRole.id))
        expiry = announcement_expiry(announcement.__table__)
        rows = chat.db.execute_query(select(announcement.id, announcement.title, announcement.summary, announcement.rich_body, announcement.published_by,
            announcement.published_at, announcement.withdrawn_at, expiry.label('expires_at'),
            (expiry <= func.current_timestamp()).label('expired')).where(announcement.published_by.is_not(None)).order_by(
            announcement.published_at.desc(), announcement.id.desc(),
        ).offset(offset).limit(limit + 1))
        rows, has_more = rows[:limit], len(rows) > limit
        names = {}
        if rows:
            for role in chat.db.execute_query(select(audience.__table__).where(audience.announcement_id.in_(
                [row['id'] for row in rows],
            )).order_by(audience.role_id)):
                names.setdefault(role['announcement_id'], []).append(role['role_name'])
        for row in rows:
            row['role_names'] = names.get(row['id'], [])
            withdrawn, expired = row.pop('withdrawn_at'), row.pop('expired')
            row['status'] = '已停止展示' if withdrawn else '已过展示期' if expired else '展示中'
            row['can_resume'] = withdrawn is not None and not expired
            for key in ('published_at', 'expires_at'):
                row[key] = row[key].isoformat(sep=' ')
    return {'announcements': rows, 'roles': roles, 'next_offset': offset + limit if has_more else None}


def manage_announcement(chat, announcement_id, action):
    announcement = AbaoAnnouncement
    expiry = announcement_expiry(announcement.__table__)
    with chat.db.transaction():
        rows = chat.db.execute_query(select(announcement.id, announcement.withdrawn_at,
            (expiry <= func.current_timestamp()).label('expired')).where(
            announcement.id == announcement_id, announcement.published_by.is_not(None),
        ).with_for_update())
        if not rows:
            return False
        if action == 'stop':
            if rows[0]['withdrawn_at'] is None:
                chat.db.execute_update(update(announcement).where(announcement.id == announcement_id)
                                       .values(withdrawn_at=func.current_timestamp()))
        elif action == 'resume':
            if rows[0]['expired']:
                raise ValueError('公告已过展示期，无法开启展示')
            if rows[0]['withdrawn_at'] is not None:
                updated = chat.db.execute_update(update(announcement).where(
                    announcement.id == announcement_id, expiry > func.current_timestamp(),
                ).values(withdrawn_at=None))
                if not updated:
                    raise ValueError('公告已过展示期，无法开启展示')
        elif action == 'delete':
            for model in (AbaoAnnouncementRead, AbaoAnnouncementAudience):
                chat.db.execute_update(delete(model).where(model.announcement_id == announcement_id))
            chat.db.execute_update(delete(announcement).where(announcement.id == announcement_id))
        else:
            raise ValueError('公告操作无效')
    return True

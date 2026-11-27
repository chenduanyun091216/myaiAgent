"""Persistent WiChat conversations and membership-scoped message operations."""

from models.wichat.entities import ChatConversation, ChatFormerUser, ChatMember, ChatMessage, ChatMessageRecall, ChatFavorite, ChatHidden, ChatAttachment, ChatSyncClock, ChatSyncEvent, AbaoMemory, AbaoMemoryDigest, AbaoPreference, AbaoCandidate, AbaoFollowUp, AbaoOutbox
from models.manager.entities import AbaoUserProfile
from models.wichat.abao import ABAO_USERNAME, ABAO_NAME, ABAO_AVATAR_PRESET, is_abao_username
import hashlib
import json
import logging
import uuid

from client.orm_client import ORMClient
from models.wichat.sync import journal


from sqlalchemy import select, insert, update, delete, func, and_, or_, not_, case, exists, literal, bindparam
from models.files.entities import StoredFile
from models.manager.entities import User


from models.storage.expressions import date_offset
from models.files.wichat_retention import SHORT_RETENTION_MIN_BYTES, wichat_expiry
from client.orm_client import missing_insert

FormerUser_table = ChatFormerUser.__table__.alias('former')
ChatFavorite_table = ChatFavorite.__table__
ChatHidden_table = ChatHidden.__table__

ChatAttachment_table = ChatAttachment.__table__
ChatConversation_table = ChatConversation.__table__
ChatFavorite_table_fav = ChatFavorite.__table__.alias('fav')
ChatMember_table_lm = ChatMember.__table__.alias('lm')
ChatMember_table_me = ChatMember.__table__.alias('me')
ChatMember_table_other = ChatMember.__table__.alias('other')
StoredFile_table = StoredFile.__table__

ChatMember_table_m = ChatMember.__table__.alias('m')
User_table_u = User.__table__.alias('u')
ChatMember_table = ChatMember.__table__
ChatMessage_table = ChatMessage.__table__
User_table = User.__table__
ChatMessage_table_x = ChatMessage.__table__.alias('x')
ChatHidden_table_h = ChatHidden.__table__.alias('h')
ChatConversation_table_c = ChatConversation.__table__.alias('c')
User_table_sender = User.__table__.alias('sender')
StoredFile_table_f = StoredFile.__table__.alias('f')
ChatAttachment_table_a = ChatAttachment.__table__.alias('a')
ChatMember_table_om = ChatMember.__table__.alias('om')
User_table_other = User.__table__.alias('other')

logger = logging.getLogger(__name__)
RECALL_WINDOW_SECONDS = 300


class WiChatService:
    def __init__(self, mysql=None):
        self.db = mysql or ORMClient()

    def init_tables(self):
        if not self.db.ensure_table_exists(ChatConversation, ChatFormerUser, ChatMember, ChatMessage, ChatMessageRecall, ChatFavorite, ChatHidden, ChatAttachment, ChatSyncClock, ChatSyncEvent, AbaoUserProfile, AbaoMemory, AbaoMemoryDigest, AbaoPreference, AbaoCandidate, AbaoFollowUp, AbaoOutbox):
            raise RuntimeError("初始化业务表失败")
        self.ensure_abao_identity()

    def ensure_abao_identity(self):
        from config import config

        if not config.ENABLE_ABAO:
            return False
        rows = self.db.execute_query(
            select(User_table.c.username, User_table.c.avatar_mode, User_table.c.avatar_preset, User_table.c.avatar_file_id).where(User_table.c.username == bindparam('p0')).limit(1),
            (ABAO_USERNAME,),
        ) or []
        if rows:
            if (rows[0].get('avatar_mode'), rows[0].get('avatar_preset'), rows[0].get('avatar_file_id')) != ('preset', ABAO_AVATAR_PRESET, None):
                self.db.execute_update(
                    update(User_table).values(avatar_mode='preset', avatar_preset=bindparam('p0'), avatar_file_id=None).where(User_table.c.username == bindparam('p1')),
                    (ABAO_AVATAR_PRESET, ABAO_USERNAME),
                )
            return
        self.db.execute_update(
            missing_insert(User_table).values(
                username=bindparam('p0'), password_hash=bindparam('p1'), full_name=bindparam('p2'),
                organization=bindparam('p3'), application_reason=bindparam('p4'), status='approved',
                is_admin=0, avatar_mode='preset', avatar_preset=bindparam('p5'),
                approved_at=func.current_timestamp(),
            ),
            (ABAO_USERNAME, '!system-account-no-login!', ABAO_NAME, '智能助手', '', ABAO_AVATAR_PRESET),
        )
        if self.db.last_error:
            raise RuntimeError("初始化 A宝系统身份失败") from self.db.last_error
        rows = self.db.execute_query(
            select(User_table.c.username).where(User_table.c.username == bindparam('p0')).limit(1),
            (ABAO_USERNAME,),
        ) or []
        if not rows:
            raise RuntimeError("A宝系统身份不可用")

    def ensure_abao_conversation(self, username):
        self.ensure_abao_identity()
        key = "|".join(sorted((username, ABAO_USERNAME)))
        rows = self.db.execute_query(
            select(ChatConversation_table.c.id).where(ChatConversation_table.c.direct_key == bindparam('p0')).limit(1),
            (key,),
        ) or []
        if rows:
            return rows[0]['id']
        conversation_id = self.direct(username, ABAO_USERNAME)
        self.db.execute_update(
            update(ChatMember_table).values(is_pinned=1).where(and_(
                ChatMember_table.c.conversation_id == bindparam('p0'),
                ChatMember_table.c.username == bindparam('p1'),
            )),
            (conversation_id, username),
        )
        return conversation_id

    def is_abao_conversation(self, conversation_id, username):
        conversation = self.conversation(conversation_id)
        return bool(
            conversation
            and conversation.get('kind') == 'direct'
            and conversation.get('direct_key') == "|".join(sorted((username, ABAO_USERNAME)))
            and self.is_member(conversation_id, username)
            and self.is_member(conversation_id, ABAO_USERNAME)
        )

    def find_message_by_client_id(self, conversation_id, sender, client_id):
        rows = self.db.execute_query(
            select(ChatMessage_table.c.id, ChatMessage_table.c.body, ChatMessage_table.c.sender, ChatMessage_table.c.kind,
                   ChatMessage_table.c.reply_meta)
            .where(and_(
                ChatMessage_table.c.conversation_id == bindparam('p0'),
                ChatMessage_table.c.sender == bindparam('p1'),
                ChatMessage_table.c.client_id == bindparam('p2'),
            )).limit(1),
            (conversation_id, sender, client_id),
        ) or []
        return rows[0] if rows else None


    def is_member(self, conversation_id, username):
        return bool(
            self.db.execute_query(
                select(literal(1)).select_from(ChatMember_table).where(
                    and_(
                        ChatMember_table.c.conversation_id == bindparam('p0'),
                        ChatMember_table.c.username == bindparam('p1'),
                    ),
                ),
                (conversation_id, username),
            ),
        )

    def conversation(self, conversation_id):
        rows = self.db.execute_query(select(*ChatConversation_table.c).select_from(ChatConversation_table).where((ChatConversation_table.c.id == bindparam('p0'))), (conversation_id,)) or []
        return rows[0] if rows else None

    def contacts(self, username):
        return self.db.execute_query(select(User_table.c.username, User_table.c.full_name, User_table.c.organization, User_table.c.avatar_mode, User_table.c.avatar_preset, User_table.c.avatar_file_id).select_from(User_table).where(and_((User_table.c.status == 'approved'), (User_table.c.username != bindparam('p0')))).order_by(User_table.c.full_name.asc(), User_table.c.username.asc()), (username,)) or []

    def forward_groups(self, username):
        return self.db.execute_query(
            select(ChatConversation_table.c.id, ChatConversation_table.c.title)
            .select_from(ChatConversation_table)
            .join(ChatMember_table, ChatMember_table.c.conversation_id == ChatConversation_table.c.id)
            .where(and_(
                ChatMember_table.c.username == bindparam('p0'),
                ChatConversation_table.c.kind == 'group',
                ChatConversation_table.c.dissolved_at.is_(None),
            ))
            .order_by(ChatConversation_table.c.title.asc(), ChatConversation_table.c.id.asc()),
            (username,),
        ) or []

    def user_profile(self, username):
        rows = self.db.execute_query(select(User_table.c.username, User_table.c.full_name, User_table.c.organization, User_table.c.application_reason, User_table.c.status, User_table.c.is_admin, User_table.c.avatar_mode, User_table.c.avatar_preset, User_table.c.avatar_file_id).select_from(User_table).where((User_table.c.username == bindparam('p0'))).limit(1), (username,)) or []
        return rows[0] if rows else None

    @staticmethod
    def scheduler_alert(message, username, *correlate):
        return exists(select(AbaoOutbox.id).where(
            AbaoOutbox.event_type == 'scheduler_failed', AbaoOutbox.username == username,
            func.substr(message.client_id, 1, 11) == 'abao-event-',
            AbaoOutbox.id == func.substr(message.client_id, 12), message.sender == ABAO_USERNAME,
        ).correlate(message.id.table, *correlate))

    @classmethod
    def unread_messages(cls):
        message = ChatMessage_table_x.c
        member = ChatMember_table_me.c
        hidden = ChatHidden_table_h.c
        return select(message.id).select_from(ChatMessage_table_x).where(
            message.conversation_id == member.conversation_id,
            message.id > member.last_read,
            message.id > member.joined_after,
            message.sender != member.username,
            message.recalled_at.is_(None),
            or_(
                and_(message.id > member.inbox_chat_read, message.id > member.inbox_alert_read),
                message.id > case(
                    (cls.scheduler_alert(message, member.username, ChatMember_table_me), member.inbox_alert_read),
                    else_=member.inbox_chat_read,
                ),
            ),
            ~exists(select(literal(1)).where(
                hidden.message_id == message.id, hidden.username == member.username,
            ).correlate(ChatMessage_table_x, ChatMember_table_me)),
        ).correlate(ChatMember_table_me)

    def conversations(self, username):
        unread = self.unread_messages()
        rows = self.db.execute_query(select(ChatConversation_table_c.c.id, ChatConversation_table_c.c.kind, case(((ChatConversation_table_c.c.kind == 'direct'), select(func.coalesce(func.nullif(User_table_u.c.full_name, ''), User_table_u.c.username, (FormerUser_table.c.username + '（已注销）'))).select_from(ChatMember_table_other).outerjoin(User_table_u, User_table_u.c.username == ChatMember_table_other.c.username).outerjoin(FormerUser_table, FormerUser_table.c.identity == ChatMember_table_other.c.username).where(and_((ChatMember_table_other.c.conversation_id == ChatConversation_table_c.c.id), (ChatMember_table_other.c.username != bindparam('p0')))).limit(1).scalar_subquery()), else_=func.coalesce(func.nullif(ChatMember_table_me.c.conversation_remark, ''), ChatConversation_table_c.c.title)).label('title'), ChatConversation_table_c.c.created_by, and_(ChatConversation_table_c.c.kind == 'direct', ChatConversation_table_c.c.direct_key.is_(None)).label('is_retired_direct'), ChatConversation_table_c.c.last_message_at, not_(ChatConversation_table_c.c.dissolved_at.is_(None)).label('is_dissolved'), ChatMember_table_me.c.is_pinned, ChatMember_table_me.c.sort_order, select(ChatMessage_table_x.c.body).select_from(ChatMessage_table_x).join(ChatMember_table_lm, (ChatMember_table_lm.c.conversation_id == ChatMessage_table_x.c.conversation_id)).where(and_(and_(and_((ChatMessage_table_x.c.conversation_id == ChatConversation_table_c.c.id), (ChatMember_table_lm.c.username == bindparam('p1'))), (ChatMessage_table_x.c.id > ChatMember_table_lm.c.joined_after)), not_(exists(select(literal(1)).select_from(ChatHidden_table_h).where(and_((ChatHidden_table_h.c.message_id == ChatMessage_table_x.c.id), (ChatHidden_table_h.c.username == ChatMember_table_lm.c.username))))))).order_by(ChatMessage_table_x.c.id.desc()).limit(1).scalar_subquery().label('last_message'), unread.with_only_columns(func.count()).scalar_subquery().label('unread'), unread.with_only_columns(func.min(ChatMessage_table_x.c.id)).scalar_subquery().label('first_unread_id'), unread.with_only_columns(func.max(ChatMessage_table_x.c.id)).scalar_subquery().label('through_message_id')).select_from(ChatConversation_table_c).join(ChatMember_table_me, (ChatMember_table_me.c.conversation_id == ChatConversation_table_c.c.id)).where(and_((ChatMember_table_me.c.username == bindparam('p2')), (ChatMember_table_me.c.is_hidden == 0))).order_by(ChatMember_table_me.c.is_pinned.desc(), ChatMember_table_me.c.sort_order.asc(), ChatConversation_table_c.c.last_message_at.desc(), ChatConversation_table_c.c.created_at.desc()), (username,username,username)) or []
        if not rows:
            return rows
        ids = [row["id"] for row in rows]
        members = self.db.execute_query(select(ChatMember_table_m.c.conversation_id, User_table_u.c.username, User_table_u.c.full_name, User_table_u.c.avatar_mode, User_table_u.c.avatar_preset, User_table_u.c.avatar_file_id).select_from(ChatMember_table_m).join(User_table_u, (User_table_u.c.username == ChatMember_table_m.c.username)).where(ChatMember_table_m.c.conversation_id.in_(ids)).order_by(ChatMember_table_m.c.joined_at.asc(), ChatMember_table_m.c.username.asc()), ()) or []
        members_by_conversation = {}
        for member in members:
            members_by_conversation.setdefault(member["conversation_id"], []).append(member)
        for row in rows:
            row["avatar_users"] = members_by_conversation.get(row["id"], [])
            row["is_abao"] = row["kind"] == 'direct' and any(member.get('username') == ABAO_USERNAME for member in row["avatar_users"])
        rows.sort(key=lambda row: not row.get("is_abao", False))
        return rows

    @journal("reorder_conversations", personal=True)
    def reorder_conversations(self, username, ids, unpin_id=None):
        ids=[str(x) for x in (ids or [])]
        if unpin_id and self.is_abao_conversation(str(unpin_id), username):
            raise PermissionError("A宝会话不支持取消置顶")
        for index, conversation_id in enumerate(ids):
            self.db.execute_update(
                update(ChatMember_table).values(sort_order=bindparam('p0')).where(
                    and_(
                        ChatMember_table.c.conversation_id == bindparam('p1'),
                        ChatMember_table.c.username == bindparam('p2'),
                    ),
                ),
                (index, conversation_id, username),
            )
        if unpin_id:
            self.db.execute_update(
                update(ChatMember_table).values(is_pinned=0).where(
                    and_(
                        ChatMember_table.c.conversation_id == bindparam('p0'),
                        ChatMember_table.c.username == bindparam('p1'),
                    ),
                ),
                (str(unpin_id), username),
            )

    @journal("pin_conversation", personal=True)
    def pin_conversation(self, conversation_id, username, pinned):
        if self.is_abao_conversation(conversation_id, username):
            raise PermissionError("A宝会话不支持置顶操作")
        if not self.is_member(conversation_id, username):
            raise PermissionError("无权访问该会话")
        self.db.execute_update(
            update(ChatMember_table).values(is_pinned=bindparam('p0')).where(and_((ChatMember_table.c.conversation_id == bindparam('p1')), (ChatMember_table.c.username == bindparam('p2')))),
            (1 if pinned else 0, conversation_id, username),
        )

    @journal("hide_conversation", personal=True)
    def hide_conversation(self, conversation_id, username):
        if self.is_abao_conversation(conversation_id, username):
            raise PermissionError("A宝会话不能删除")
        if not self.is_member(conversation_id, username):
            raise PermissionError("无权访问该会话")
        self.db.execute_update(
            update(ChatMember_table).values(is_hidden=1).where(and_((ChatMember_table.c.conversation_id == bindparam('p0')), (ChatMember_table.c.username == bindparam('p1')))),
            (conversation_id, username),
        )

    @journal("add_group_members")
    def add_group_members(self, conversation_id, usernames, actor):
        if not self.is_member(conversation_id, actor):
            raise PermissionError("无权访问该会话")
        conversation = self.conversation(conversation_id)
        if not conversation or conversation.get("kind") != "group":
            raise ValueError("讨论组不存在")
        if conversation.get("dissolved_at"):
            raise PermissionError("讨论组已解散，不能添加成员")
        names = list(dict.fromkeys(str(name).strip() for name in usernames if str(name).strip()))
        if not names:
            raise ValueError("请选择要添加的成员")
        if any(is_abao_username(name) for name in names):
            raise ValueError("A宝目前仅支持一对一私聊")
        approved = self.db.execute_query(
            select(User_table.c.username).select_from(User_table).where(and_((User_table.c.status == 'approved'), User_table.c.username.in_(names))), ()
        ) or []
        approved_names = {row["username"] for row in approved}
        if approved_names != set(names):
            raise ValueError("用户不存在或未审批")
        self.db.execute_many(
            missing_insert(ChatMember_table).values(conversation_id=bindparam('p0'), username=bindparam('p1'), joined_after=select(func.coalesce(func.max(ChatMessage_table.c.id), 0)).where(ChatMessage_table.c.conversation_id == bindparam('p2')).scalar_subquery()),
            [(conversation_id, name, conversation_id) for name in names],
        )


    @journal("remove_group_member")
    def remove_group_member(self, conversation_id, username):
        if is_abao_username(username):
            raise PermissionError("不能移除讨论组中的A宝")
        self.db.execute_update(
            delete(ChatMember_table).where(and_((ChatMember_table.c.conversation_id == bindparam('p0')), (ChatMember_table.c.username == bindparam('p1')))),
            (conversation_id, username),
        )

    @journal("rename_group")
    def rename_group(self, conversation_id, title):
        self.db.execute_update(
            update(ChatConversation_table).values(title=bindparam('p0')).where((ChatConversation_table.c.id == bindparam('p1'))), (title, conversation_id)
        )

    @journal("update_group_remark", personal=True)
    def update_group_remark(self, conversation_id, username, remark):
        self.db.execute_update(
            update(ChatMember_table).values(conversation_remark=bindparam('p0')).where(and_((ChatMember_table.c.conversation_id == bindparam('p1')), (ChatMember_table.c.username == bindparam('p2')))),
            (remark, conversation_id, username),
        )

    def group_details(self, conversation_id, username):
        conversation = self.conversation(conversation_id)
        if not conversation or conversation.get("kind") != "group":
            return None
        members = self.db.execute_query(select(ChatMember_table_m.c.username, User_table_u.c.full_name, User_table_u.c.avatar_mode, User_table_u.c.avatar_preset, User_table_u.c.avatar_file_id, ChatMember_table_m.c.conversation_remark).select_from(ChatMember_table_m).join(User_table_u, (User_table_u.c.username == ChatMember_table_m.c.username)).where((ChatMember_table_m.c.conversation_id == bindparam('p0'))).order_by(case(((ChatMember_table_m.c.username == bindparam('p1')), 0), else_=1).asc(), ChatMember_table_m.c.joined_at.asc(), ChatMember_table_m.c.username.asc()),
            (conversation_id, conversation.get("created_by"))) or []
        current_member = next((member for member in members if member.get("username") == username), None)
        if not current_member:
            raise PermissionError("无权访问该会话")
        return {
            "members": members,
            "title": conversation.get("title") or "讨论组",
            "remark": current_member.get("conversation_remark") or "",
            "created_by": conversation.get("created_by"),
            "is_dissolved": bool(conversation.get("dissolved_at")),
        }

    @journal("disband_group")
    def disband_group(self, conversation_id, username):
        conversation = self.conversation(conversation_id)
        if not conversation or conversation.get("kind") != "group":
            raise ValueError("讨论组不存在")
        if conversation.get("created_by") != username or not self.is_member(conversation_id, username):
            raise PermissionError("仅讨论组创建者可以解散讨论组")
        if conversation.get("dissolved_at"):
            return False
        return bool(self.db.execute_update(
            update(ChatConversation_table).values(dissolved_at=func.current_timestamp()).where(and_((ChatConversation_table.c.id == bindparam('p0')), ChatConversation_table.c.dissolved_at.is_(None))),
            (conversation_id,),
        ))

    def ensure_sendable(self, conversation_id, username):
        if not self.is_member(conversation_id, username):
            raise PermissionError("无权访问该会话")
        conversation = self.conversation(conversation_id)
        if conversation and conversation.get("kind") == "group" and conversation.get("dissolved_at"):
            raise PermissionError("讨论组已解散，仅可查看历史聊天记录")
        if conversation and conversation.get("kind") == "direct":
            member = ChatMember_table.c
            available = self.db.execute_query(select(literal(1)).select_from(ChatMember_table).join(
                User_table, User_table.c.username == member.username,
            ).where(member.conversation_id == conversation_id, member.username != username,
                    User_table.c.status == 'approved').limit(1))
            if not available:
                raise PermissionError("对方账号当前不可接收消息，仅可查看历史聊天记录")
        return conversation

    @journal("read", personal=True)
    def mark_read(self, conversation_id, username, message_id):
        return self._advance_read(conversation_id, username, message_id)

    def _advance_read(self, conversation_id, username, message_id, position=ChatMember_table.c.last_read):
        return self.db.execute_update(
            update(ChatMember_table).values({position: bindparam('p0')}).where(and_((ChatMember_table.c.conversation_id == bindparam('p1')), (ChatMember_table.c.username == bindparam('p2')), position < bindparam('p0'))),
            (message_id, conversation_id, username),
        )

    @journal("read", personal=True)
    def mark_inbox_read(self, conversation_id, username, message_id, category=None):
        with self.db.transaction():
            member = ChatMember_table.c
            message = ChatMessage_table.c
            statement = select(message.id).select_from(ChatMessage_table).join(
                ChatMember_table, member.conversation_id == message.conversation_id,
            ).where(
                member.username == username, member.is_hidden == 0,
                message.conversation_id == conversation_id, message.id == message_id,
                message.id > member.joined_after,
                ~exists(select(literal(1)).where(
                    ChatHidden_table.c.username == username, ChatHidden_table.c.message_id == message_id,
                )),
            )
            position = member.last_read
            if category is not None:
                scheduler = self.scheduler_alert(message, username)
                statement = statement.where(message.sender != username, scheduler if category == 'alert' else ~scheduler)
                position = member.inbox_alert_read if category == 'alert' else member.inbox_chat_read
            visible = self.db.execute_query(statement.with_for_update())
            if not visible:
                raise PermissionError("消息不存在或当前不可见")
            return self._advance_read(conversation_id, username, message_id, position)

    @journal("add_favorites", personal=True)
    def add_favorites(self, username, message_ids):
        for message_id in message_ids:
            visible = self.db.execute_query(select(literal(1)).select_from(ChatMessage_table_x).join(ChatMember_table_m, (ChatMember_table_m.c.conversation_id == ChatMessage_table_x.c.conversation_id)).where(ChatMessage_table_x.c.recalled_at.is_(None), and_(and_(and_((ChatMessage_table_x.c.id == bindparam('p0')), (ChatMember_table_m.c.username == bindparam('p1'))), (ChatMessage_table_x.c.id > ChatMember_table_m.c.joined_after)), not_(exists(select(literal(1)).select_from(ChatHidden_table_h).where(and_((ChatHidden_table_h.c.username == bindparam('p2')), (ChatHidden_table_h.c.message_id == ChatMessage_table_x.c.id))))))).limit(1).with_for_update(), (message_id, username, username)) or []
            if visible:
                self.db.execute_update(
                    missing_insert(ChatFavorite_table).values(username=bindparam('p0'), message_id=bindparam('p1')),
                    (username, message_id),
                )

    @journal("remove_favorites", personal=True)
    def remove_favorites(self, username, message_ids):
        if not message_ids:
            return
        result = self.db.execute_update(
            delete(ChatFavorite_table).where(and_(ChatFavorite_table.c.username == bindparam('p0'), ChatFavorite_table.c.message_id.in_(message_ids))),
            (username,),
        )
        if not result and getattr(self.db, "last_error", None):
            raise ValueError("取消收藏失败")

    def favorites(self, username, limit=200):
        limit = min(200, max(1, int(limit)))
        return self.db.execute_query(select(ChatMessage_table_x.c.id, ChatMessage_table_x.c.conversation_id, ChatMessage_table_x.c.sender, ChatMessage_table_x.c.body, ChatMessage_table_x.c.attachment_id, ChatMessage_table_x.c.created_at, func.coalesce(StoredFile_table_f.c.original_name, ChatAttachment_table_a.c.original_name).label('attachment_name'), func.coalesce(StoredFile_table_f.c.media_type, ChatAttachment_table_a.c.media_type).label('attachment_type'), func.coalesce(StoredFile_table_f.c.size_bytes, ChatAttachment_table_a.c.size_bytes).label('attachment_size'), case((and_(not_(ChatMessage_table_x.c.attachment_id.is_(None)), (or_(or_(not_(ChatAttachment_table_a.c.expired_at.is_(None)), StoredFile_table_f.c.file_id.is_(None)), (wichat_expiry(StoredFile_table_f) <= func.current_timestamp())))), 1), else_=0).label('attachment_expired'), func.coalesce(User_table_u.c.full_name, (FormerUser_table.c.username + '（已注销）'), ChatMessage_table_x.c.sender).label('full_name'), User_table_u.c.avatar_mode, User_table_u.c.avatar_preset, User_table_u.c.avatar_file_id, (ChatMessage_table_x.c.sender == bindparam('p0')).label('mine')).select_from(ChatFavorite_table_fav).join(ChatMessage_table_x, (ChatMessage_table_x.c.id == ChatFavorite_table_fav.c.message_id)).join(ChatMember_table_m, and_((ChatMember_table_m.c.conversation_id == ChatMessage_table_x.c.conversation_id), (ChatMember_table_m.c.username == ChatFavorite_table_fav.c.username))).outerjoin(User_table_u, User_table_u.c.username == ChatMessage_table_x.c.sender).outerjoin(FormerUser_table, FormerUser_table.c.identity == ChatMessage_table_x.c.sender).join(StoredFile_table_f, (StoredFile_table_f.c.file_id == ChatMessage_table_x.c.attachment_id), isouter=True).join(ChatAttachment_table_a, and_(and_((ChatAttachment_table_a.c.conversation_id == ChatMessage_table_x.c.conversation_id), (ChatAttachment_table_a.c.message_id == ChatMessage_table_x.c.id)), (ChatAttachment_table_a.c.file_id == ChatMessage_table_x.c.attachment_id)), isouter=True).where(and_(and_((ChatFavorite_table_fav.c.username == bindparam('p1')), (ChatMessage_table_x.c.id > ChatMember_table_m.c.joined_after)), not_(exists(select(literal(1)).select_from(ChatHidden_table_h).where(and_((ChatHidden_table_h.c.username == ChatFavorite_table_fav.c.username), (ChatHidden_table_h.c.message_id == ChatMessage_table_x.c.id))))))).order_by(ChatFavorite_table_fav.c.created_at.desc()).limit(bindparam('p2')), (username, username, limit)) or []

    @journal("forward")
    def forward_messages(self, username, conversation_ids, message_ids, batch_id=None, usernames=()):
        if not (conversation_ids or usernames) or not message_ids:
            return 0
        batch_id = batch_id or uuid.uuid4().hex
        with self.db.transaction():
            targets = list(conversation_ids) + [self.direct(username, name) for name in usernames if name != username]
            targets = list(dict.fromkeys(targets))
            if not targets:
                return 0
            for target in targets:
                self.ensure_sendable(target, username)
            message_ids = list(dict.fromkeys(message_ids))
            originals = self.db.execute_query(select(*ChatMessage_table_x.c).select_from(ChatMessage_table_x).join(ChatMember_table_m, (ChatMember_table_m.c.conversation_id == ChatMessage_table_x.c.conversation_id)).where(ChatMessage_table_x.c.recalled_at.is_(None), and_(and_(and_(ChatMessage_table_x.c.id.in_(message_ids), (ChatMember_table_m.c.username == bindparam('p0'))), (ChatMessage_table_x.c.id > ChatMember_table_m.c.joined_after)), not_(exists(select(literal(1)).select_from(ChatHidden_table_h).where(and_((ChatHidden_table_h.c.message_id == ChatMessage_table_x.c.id), (ChatHidden_table_h.c.username == bindparam('p1')))))))).order_by(ChatMessage_table_x.c.id).with_for_update(),
                (username, username)) or []
            originals_by_id = {row["id"]: row for row in originals}
            if len(originals_by_id) != len(message_ids):
                raise PermissionError("部分原消息不存在或不可访问，未转发任何消息")
            for original in originals:
                file_id = original.get("attachment_id")
                if file_id and not self.db.execute_query(
                    select(literal(1)).select_from(StoredFile_table).where(and_(and_((StoredFile_table.c.file_id == bindparam('p0')), (StoredFile_table.c.source == 'microchat')), (wichat_expiry(StoredFile_table) > func.current_timestamp()))), (file_id,)
                ):
                    raise PermissionError("文件已过期，无法转发")
            forwarded = 0
            for target in targets:
                for message_id in message_ids:
                    original = originals_by_id[message_id]
                    client_id = hashlib.sha256(f"forward:{batch_id}:{message_id}".encode()).hexdigest()
                    self.send(
                        target, username, original.get("body") or "", client_id,
                        original.get("attachment_id"),
                        {"sender": original["sender"], "message_id": original["id"]},
                    )
                    forwarded += 1
            return forwarded

    @journal("recall")
    def recall_message(self, cid, username, message_id):
        message = ChatMessage_table.c
        member = ChatMember_table.c
        conversation = ChatConversation_table.c
        now = func.current_timestamp()
        with self.db.transaction():
            rows = self.db.execute_query(select(
                message.recalled_at,
                and_(message.created_at <= now, message.created_at > date_offset(now, -RECALL_WINDOW_SECONDS, 'SECOND')).label('in_window'),
                (message.generation_until > now).label('generating'),
            ).select_from(ChatMessage_table).join(
                ChatMember_table, member.conversation_id == message.conversation_id,
            ).join(ChatConversation_table, conversation.id == message.conversation_id).where(
                message.id == message_id, message.conversation_id == cid,
                message.sender == username, member.username == username,
                message.id > member.joined_after, conversation.dissolved_at.is_(None),
                conversation.kind.in_(('direct', 'group')),
            ).with_for_update()) or []
            if not rows:
                raise PermissionError("只能撤回当前会话中自己发送的消息")
            row = rows[0]
            if row['recalled_at']:
                return {'message_id': message_id, 'recalled_at': row['recalled_at'], 'changed': False}
            if row['generating']:
                raise ValueError("请等待 AI 生成完成后再撤回")
            if not row['in_window']:
                raise ValueError("只能撤回发送后 5 分钟内的消息")
            self.db.execute_update(update(ChatMessage_table).where(message.id == message_id).values(
                recalled_at=now, body='消息已撤回', attachment_id=None, forward_meta=None,
                reply_meta=None, llm_answer=None, kind='normal', generation_token=None, generation_until=None,
            ))
            recalled_at = self.db.execute_query(select(message.recalled_at).where(message.id == message_id))[0]['recalled_at']
            self.db.execute_update(insert(ChatMessageRecall).values(
                message_id=message_id, conversation_id=cid, sender=username, actor=username, recalled_at=recalled_at,
            ))
            self.db.execute_update(delete(ChatFavorite_table).where(ChatFavorite_table.c.message_id == message_id))
            self.db.execute_update(delete(ChatAttachment_table).where(ChatAttachment_table.c.message_id == message_id))
            reference_id = func.json_extract(case((func.json_valid(message.reply_meta) == 1, message.reply_meta), else_='{}'), '$.message_id')
            self.db.execute_update(update(ChatMessage_table).where(
                message.conversation_id == cid, reference_id == message_id,
            ).values(reply_meta=json.dumps({'message_id': message_id, 'body': '消息已撤回'}, ensure_ascii=False)))
            return {'message_id': message_id, 'recalled_at': recalled_at, 'changed': True}

    @journal("generation_start")
    def begin_message_generation(self, cid, username, message_id):
        message = ChatMessage_table.c
        now = func.current_timestamp()
        token = uuid.uuid4().hex
        # A worker that dies mid-stream must retain the guard through the entire recall window.
        with self.db.transaction():
            claimed = self.db.execute_update(update(ChatMessage_table).where(
                message.id == message_id, message.conversation_id == cid,
                message.sender == username, message.recalled_at.is_(None),
                or_(message.generation_until.is_(None), message.generation_until <= now),
            ).values(generation_token=token, generation_until=date_offset(now, 600, 'SECOND')))
        return token if claimed else None

    @journal("generation_end")
    def end_message_generation(self, cid, username, message_id, token):
        message = ChatMessage_table.c
        with self.db.transaction():
            return self.db.execute_update(update(ChatMessage_table).where(
                message.id == message_id, message.conversation_id == cid,
                message.sender == username, message.generation_token == token,
            ).values(generation_token=None, generation_until=None))

    @journal("hide_messages", personal=True)
    def hide_messages(self, username, message_ids):
        for message_id in message_ids:
            rows = self.db.execute_query(
                select(ChatMessage_table.c.conversation_id).select_from(ChatMessage_table).where((ChatMessage_table.c.id == bindparam('p0'))), (message_id,)
            ) or []
            if rows and self.is_member(rows[0]["conversation_id"], username):
                self.db.execute_update(
                    missing_insert(ChatHidden_table).values(username=bindparam('p0'), message_id=bindparam('p1')),
                    (username, message_id),
                )

    def search(self, username, query, limit=30, conversation_id=None):
        query = str(query or "").strip()[:100]
        if not query: return {"users": [], "messages": []}
        limit = min(50, max(1, int(limit)))
        users = [] if conversation_id else self.db.execute_query(select(User_table.c.username, User_table.c.full_name, User_table.c.avatar_mode, User_table.c.avatar_preset, User_table.c.avatar_file_id).select_from(User_table).where(and_(and_((User_table.c.status == 'approved'), (User_table.c.username != bindparam('p0'))), (or_((func.instr(User_table.c.username, bindparam('p1')) > 0), (func.instr(func.coalesce(User_table.c.full_name, ''), bindparam('p2')) > 0))))).order_by(User_table.c.full_name.asc(), User_table.c.username.asc()).limit(bindparam('p3')), (username,query,query,limit)) or []
        conversation_filter = " AND x.conversation_id=%s" if conversation_id else ""
        params = [username, username, username]
        if conversation_id: params.append(conversation_id)
        params.extend([query, query, limit])
        messages = self.db.execute_query((select(ChatMessage_table_x.c.id, ChatMessage_table_x.c.conversation_id, ChatMessage_table_x.c.sender, func.coalesce(func.nullif(User_table_sender.c.full_name, ''), (FormerUser_table.c.username + '（已注销）'), ChatMessage_table_x.c.sender).label('sender_name'), ChatMessage_table_x.c.body, ChatMessage_table_x.c.attachment_id, func.coalesce(StoredFile_table_f.c.original_name, ChatAttachment_table_a.c.original_name).label('attachment_name'), func.coalesce(StoredFile_table_f.c.media_type, ChatAttachment_table_a.c.media_type).label('attachment_type'), case((and_(not_(ChatMessage_table_x.c.attachment_id.is_(None)), (or_(or_(not_(ChatAttachment_table_a.c.expired_at.is_(None)), StoredFile_table_f.c.file_id.is_(None)), (wichat_expiry(StoredFile_table_f) <= func.current_timestamp())))), 1), else_=0).label('attachment_expired'), ChatMessage_table_x.c.created_at, case(((ChatConversation_table_c.c.kind == 'direct'), select(func.coalesce(func.nullif(User_table_other.c.full_name, ''), User_table_other.c.username, '已注销的会话')).select_from(ChatMember_table_om).outerjoin(User_table_other, User_table_other.c.username == ChatMember_table_om.c.username).where(and_((ChatMember_table_om.c.conversation_id == ChatConversation_table_c.c.id), (ChatMember_table_om.c.username != bindparam('p0')))).limit(1).scalar_subquery()), else_=ChatConversation_table_c.c.title).label('conversation_title')).select_from(ChatMessage_table_x).join(ChatMember_table_m, and_((ChatMember_table_m.c.conversation_id == ChatMessage_table_x.c.conversation_id), (ChatMember_table_m.c.username == bindparam('p1')))).join(ChatConversation_table_c, (ChatConversation_table_c.c.id == ChatMessage_table_x.c.conversation_id)).outerjoin(User_table_sender, User_table_sender.c.username == ChatMessage_table_x.c.sender).outerjoin(FormerUser_table, FormerUser_table.c.identity == ChatMessage_table_x.c.sender).join(StoredFile_table_f, (StoredFile_table_f.c.file_id == ChatMessage_table_x.c.attachment_id), isouter=True).join(ChatAttachment_table_a, and_(and_((ChatAttachment_table_a.c.conversation_id == ChatMessage_table_x.c.conversation_id), (ChatAttachment_table_a.c.message_id == ChatMessage_table_x.c.id)), (ChatAttachment_table_a.c.file_id == ChatMessage_table_x.c.attachment_id)), isouter=True).where(ChatMessage_table_x.c.recalled_at.is_(None), and_(and_((ChatMessage_table_x.c.id > ChatMember_table_m.c.joined_after), not_(exists(select(literal(1)).select_from(ChatHidden_table_h).where(and_((ChatHidden_table_h.c.username == bindparam('p2')), (ChatHidden_table_h.c.message_id == ChatMessage_table_x.c.id)))))), (or_((func.instr(ChatMessage_table_x.c.body, bindparam('p3')) > 0), (func.instr(func.coalesce(StoredFile_table_f.c.original_name, ChatAttachment_table_a.c.original_name, ''), bindparam('p4')) > 0))))).order_by(ChatMessage_table_x.c.id.desc()).limit(bindparam('p5')) .where(ChatMessage_table_x.c.conversation_id == conversation_id) if conversation_id else select(ChatMessage_table_x.c.id, ChatMessage_table_x.c.conversation_id, ChatMessage_table_x.c.sender, func.coalesce(func.nullif(User_table_sender.c.full_name, ''), (FormerUser_table.c.username + '（已注销）'), ChatMessage_table_x.c.sender).label('sender_name'), ChatMessage_table_x.c.body, ChatMessage_table_x.c.attachment_id, func.coalesce(StoredFile_table_f.c.original_name, ChatAttachment_table_a.c.original_name).label('attachment_name'), func.coalesce(StoredFile_table_f.c.media_type, ChatAttachment_table_a.c.media_type).label('attachment_type'), case((and_(not_(ChatMessage_table_x.c.attachment_id.is_(None)), (or_(or_(not_(ChatAttachment_table_a.c.expired_at.is_(None)), StoredFile_table_f.c.file_id.is_(None)), (wichat_expiry(StoredFile_table_f) <= func.current_timestamp())))), 1), else_=0).label('attachment_expired'), case((StoredFile_table_f.c.expires_at.is_not(None), case((StoredFile_table_f.c.size_bytes >= SHORT_RETENTION_MIN_BYTES, 30), else_=180))).label('attachment_retention_days'), ChatMessage_table_x.c.created_at, case(((ChatConversation_table_c.c.kind == 'direct'), select(func.coalesce(func.nullif(User_table_other.c.full_name, ''), User_table_other.c.username, '已注销的会话')).select_from(ChatMember_table_om).outerjoin(User_table_other, User_table_other.c.username == ChatMember_table_om.c.username).where(and_((ChatMember_table_om.c.conversation_id == ChatConversation_table_c.c.id), (ChatMember_table_om.c.username != bindparam('p0')))).limit(1).scalar_subquery()), else_=ChatConversation_table_c.c.title).label('conversation_title')).select_from(ChatMessage_table_x).join(ChatMember_table_m, and_((ChatMember_table_m.c.conversation_id == ChatMessage_table_x.c.conversation_id), (ChatMember_table_m.c.username == bindparam('p1')))).join(ChatConversation_table_c, (ChatConversation_table_c.c.id == ChatMessage_table_x.c.conversation_id)).outerjoin(User_table_sender, User_table_sender.c.username == ChatMessage_table_x.c.sender).outerjoin(FormerUser_table, FormerUser_table.c.identity == ChatMessage_table_x.c.sender).join(StoredFile_table_f, (StoredFile_table_f.c.file_id == ChatMessage_table_x.c.attachment_id), isouter=True).join(ChatAttachment_table_a, and_(and_((ChatAttachment_table_a.c.conversation_id == ChatMessage_table_x.c.conversation_id), (ChatAttachment_table_a.c.message_id == ChatMessage_table_x.c.id)), (ChatAttachment_table_a.c.file_id == ChatMessage_table_x.c.attachment_id)), isouter=True).where(ChatMessage_table_x.c.recalled_at.is_(None), and_(and_((ChatMessage_table_x.c.id > ChatMember_table_m.c.joined_after), not_(exists(select(literal(1)).select_from(ChatHidden_table_h).where(and_((ChatHidden_table_h.c.username == bindparam('p2')), (ChatHidden_table_h.c.message_id == ChatMessage_table_x.c.id)))))), (or_((func.instr(ChatMessage_table_x.c.body, bindparam('p3')) > 0), (func.instr(func.coalesce(StoredFile_table_f.c.original_name, ChatAttachment_table_a.c.original_name, ''), bindparam('p4')) > 0))))).order_by(ChatMessage_table_x.c.id.desc()).limit(bindparam('p5'))), (username, username, username, query, query, limit)) or []
        return {"users": users, "messages": messages}

    @journal("direct")
    def direct(self, username, other):
        if not self.db.execute_query(select(literal(1)).select_from(User_table).where(and_((User_table.c.username == bindparam('p0')), (User_table.c.status == 'approved'))), (other,)):
            raise ValueError("用户不存在或未审批")
        key = "|".join(sorted((username, other)))
        rows = self.db.execute_query(select(ChatConversation_table.c.id).select_from(ChatConversation_table).where((ChatConversation_table.c.direct_key == bindparam('p0'))), (key,)) or []
        cid = rows[0]["id"] if rows else uuid.uuid4().hex
        if not rows:
            self.db.execute_update(
                missing_insert(ChatConversation_table).values(
                    id=bindparam('p0'),
                    kind='direct',
                    direct_key=bindparam('p1'),
                    created_by=bindparam('p2'),
                ),
                (cid, key, username),
            )
            self.db.execute_many(missing_insert(ChatMember_table).values(conversation_id=bindparam('p0'), username=bindparam('p1')), [(cid, username),(cid,other)])
            rows = self.db.execute_query(select(ChatConversation_table.c.id).select_from(ChatConversation_table).where((ChatConversation_table.c.direct_key == bindparam('p0'))), (key,)) or []
            if rows: cid=rows[0]["id"]
        self.db.execute_update(
            update(ChatMember_table).values(is_hidden=0).where(
                and_(
                    ChatMember_table.c.conversation_id == bindparam('p0'),
                    ChatMember_table.c.username == bindparam('p1'),
                ),
            ),
            (cid, username),
        )
        return cid

    @journal("create_group")
    def create_group(self, username, title, members):
        self.ensure_abao_identity()
        cid=uuid.uuid4().hex
        self.db.execute_update(insert(ChatConversation_table).values(id=bindparam('p0'), kind='group', title=bindparam('p1'), created_by=bindparam('p2')),(cid,title,username))
        names={username, ABAO_USERNAME}
        for name in members:
            if is_abao_username(name):
                continue
            if self.db.execute_query(select(literal(1)).select_from(User_table).where(and_((User_table.c.username == bindparam('p0')), (User_table.c.status == 'approved'))),(name,)): names.add(name)
        self.db.execute_many(missing_insert(ChatMember_table).values(conversation_id=bindparam('p0'), username=bindparam('p1')),[(cid,n) for n in names])
        return cid

    def messages(self, cid, username, before=0, limit=30, after=0, message_ids=None):
        statement = select(exists(select(literal(1)).select_from(ChatFavorite_table_fav).where(and_(ChatFavorite_table_fav.c.message_id == ChatMessage_table_x.c.id, ChatFavorite_table_fav.c.username == bindparam('p0')))).label('is_favorite'), ChatMessage_table_x.c.id, ChatMessage_table_x.c.recalled_at, and_(ChatMessage_table_x.c.recalled_at.is_(None), ChatMessage_table_x.c.created_at <= func.current_timestamp(), ChatMessage_table_x.c.created_at > date_offset(func.current_timestamp(), -RECALL_WINDOW_SECONDS, 'SECOND'), or_(ChatMessage_table_x.c.generation_until.is_(None), ChatMessage_table_x.c.generation_until <= func.current_timestamp())).label('recallable'), ChatMessage_table_x.c.sender, ChatMessage_table_x.c.body, ChatMessage_table_x.c.attachment_id, ChatMessage_table_x.c.forward_meta, ChatMessage_table_x.c.reply_meta, ChatMessage_table_x.c.kind, ChatMessage_table_x.c.llm_answer, ChatMessage_table_x.c.created_at, func.coalesce(StoredFile_table_f.c.original_name, ChatAttachment_table_a.c.original_name).label('attachment_name'), func.coalesce(StoredFile_table_f.c.media_type, ChatAttachment_table_a.c.media_type).label('attachment_type'), func.coalesce(StoredFile_table_f.c.size_bytes, ChatAttachment_table_a.c.size_bytes).label('attachment_size'), case((and_(not_(ChatMessage_table_x.c.attachment_id.is_(None)), (or_(or_(not_(ChatAttachment_table_a.c.expired_at.is_(None)), StoredFile_table_f.c.file_id.is_(None)), (wichat_expiry(StoredFile_table_f) <= func.current_timestamp())))), 1), else_=0).label('attachment_expired'), case((StoredFile_table_f.c.expires_at.is_not(None), case((StoredFile_table_f.c.size_bytes >= SHORT_RETENTION_MIN_BYTES, 30), else_=180))).label('attachment_retention_days'), func.coalesce(User_table_u.c.full_name, (FormerUser_table.c.username + '（已注销）'), ChatMessage_table_x.c.sender).label('full_name'), User_table_u.c.avatar_mode, User_table_u.c.avatar_preset, User_table_u.c.avatar_file_id, (ChatMessage_table_x.c.sender == bindparam('p0')).label('mine')).select_from(ChatMessage_table_x).join(ChatMember_table_m, (ChatMember_table_m.c.conversation_id == ChatMessage_table_x.c.conversation_id)).join(StoredFile_table_f, (StoredFile_table_f.c.file_id == ChatMessage_table_x.c.attachment_id), isouter=True).join(ChatAttachment_table_a, and_(and_((ChatAttachment_table_a.c.conversation_id == ChatMessage_table_x.c.conversation_id), (ChatAttachment_table_a.c.message_id == ChatMessage_table_x.c.id)), (ChatAttachment_table_a.c.file_id == ChatMessage_table_x.c.attachment_id)), isouter=True).outerjoin(User_table_u, User_table_u.c.username == ChatMessage_table_x.c.sender).outerjoin(FormerUser_table, FormerUser_table.c.identity == ChatMessage_table_x.c.sender).where(and_(and_(and_(and_((ChatMessage_table_x.c.conversation_id == bindparam('p1')), (ChatMember_table_m.c.username == bindparam('p2'))), (ChatMessage_table_x.c.id > ChatMember_table_m.c.joined_after)), (or_((bindparam('p3') == 0), (ChatMessage_table_x.c.id < bindparam('p4'))))), not_(exists(select(literal(1)).select_from(ChatHidden_table_h).where(and_((ChatHidden_table_h.c.message_id == ChatMessage_table_x.c.id), (ChatHidden_table_h.c.username == bindparam('p5')))))))).order_by(ChatMessage_table_x.c.id.desc()).limit(bindparam('p6'))
        if after:
            statement = statement.where(ChatMessage_table_x.c.id > after).order_by(None).order_by(ChatMessage_table_x.c.id.asc())
        if message_ids is not None:
            statement = statement.where(ChatMessage_table_x.c.id.in_(message_ids))
        return self.db.execute_query(statement, (username,cid,username,before,before,username,limit)) or []

    def quoted_message(self, cid, username, message_id):
        expired = case((and_(
            not_(ChatMessage_table_x.c.attachment_id.is_(None)),
            or_(
                or_(not_(ChatAttachment_table_a.c.expired_at.is_(None)), StoredFile_table_f.c.file_id.is_(None)),
                wichat_expiry(StoredFile_table_f) <= func.current_timestamp(),
            ),
        ), 1), else_=0).label('attachment_expired')
        hidden_for_user = exists(
            select(literal(1)).select_from(ChatHidden_table_h).where(and_(
                ChatHidden_table_h.c.username == bindparam('p3'),
                ChatHidden_table_h.c.message_id == ChatMessage_table_x.c.id,
            ))
        )
        rows = self.db.execute_query(
            select(
                ChatMessage_table_x.c.id,
                ChatMessage_table_x.c.client_id,
                ChatMessage_table_x.c.reply_meta,
                ChatMessage_table_x.c.sender,
                func.coalesce(func.nullif(User_table_u.c.full_name, ''), (FormerUser_table.c.username + '（已注销）'), ChatMessage_table_x.c.sender).label('sender_name'),
                ChatMessage_table_x.c.body,
                ChatMessage_table_x.c.attachment_id,
                func.coalesce(StoredFile_table_f.c.original_name, ChatAttachment_table_a.c.original_name).label('attachment_name'),
                expired,
            ).select_from(ChatMessage_table_x)
            .join(ChatMember_table_m, and_(
                ChatMember_table_m.c.conversation_id == ChatMessage_table_x.c.conversation_id,
                ChatMember_table_m.c.username == bindparam('p0'),
            ))
            .outerjoin(User_table_u, User_table_u.c.username == ChatMessage_table_x.c.sender).outerjoin(FormerUser_table, FormerUser_table.c.identity == ChatMessage_table_x.c.sender)
            .join(StoredFile_table_f, StoredFile_table_f.c.file_id == ChatMessage_table_x.c.attachment_id, isouter=True)
            .join(ChatAttachment_table_a, and_(
                ChatAttachment_table_a.c.conversation_id == ChatMessage_table_x.c.conversation_id,
                ChatAttachment_table_a.c.message_id == ChatMessage_table_x.c.id,
                ChatAttachment_table_a.c.file_id == ChatMessage_table_x.c.attachment_id,
            ), isouter=True)
            .where(and_(
                ChatMessage_table_x.c.id == bindparam('p1'),
                ChatMessage_table_x.c.conversation_id == bindparam('p2'),
                ChatMessage_table_x.c.id > ChatMember_table_m.c.joined_after,
                not_(hidden_for_user),
                ChatMessage_table_x.c.recalled_at.is_(None),
            )).limit(1),
            (username, message_id, cid, username),
        ) or []
        return rows[0] if rows else None

    @journal("send")
    def send(self,cid,username,body,client_id,attachment_id=None,forward_meta=None,reply_meta=None,kind='normal',llm_answer=None):
        conversation = self.ensure_sendable(cid, username)
        meta=json.dumps(forward_meta,ensure_ascii=False) if forward_meta else None
        reply=json.dumps(reply_meta,ensure_ascii=False) if reply_meta else None
        with self.db.transaction():
            if reply_meta and reply_meta.get('message_id'):
                source = ChatMessage_table.c
                if not self.db.execute_query(select(source.id).where(
                    source.id == reply_meta['message_id'], source.conversation_id == cid,
                    source.recalled_at.is_(None),
                ).with_for_update()):
                    raise ValueError("引用消息已撤回或不可访问")
            if attachment_id:
                file_rows=self.db.execute_query(select(StoredFile_table.c.source, StoredFile_table.c.created_by, StoredFile_table.c.original_name, StoredFile_table.c.media_type, StoredFile_table.c.size_bytes, (wichat_expiry(StoredFile_table) > func.current_timestamp()).label('within_retention')).select_from(StoredFile_table).where((StoredFile_table.c.file_id == bindparam('p0'))).with_for_update(),(attachment_id,)) or []
                if not file_rows or file_rows[0].get("source")!="microchat":
                    expired=self.db.execute_query(select(literal(1)).select_from(ChatAttachment_table).where(and_((ChatAttachment_table.c.file_id == bindparam('p0')), not_(ChatAttachment_table.c.expired_at.is_(None)))).limit(1),(attachment_id,)) or []
                    raise PermissionError("文件已过期" if expired else "附件无效")
                if not file_rows[0].get("within_retention"):
                    raise PermissionError("文件已过期")
                if file_rows[0].get("created_by")!=username and not self.db.execute_query(select(literal(1)).select_from(ChatAttachment_table_a).join(ChatMember_table_m, (ChatMember_table_m.c.conversation_id == ChatAttachment_table_a.c.conversation_id)).where(and_((ChatAttachment_table_a.c.file_id == bindparam('p0')), (ChatMember_table_m.c.username == bindparam('p1')))).limit(1),(attachment_id,username)):
                    raise PermissionError("无权转发该附件")
            # Lock the conversation before checking the client ID, including in polling-only mode.
            self.db.execute_update(update(ChatConversation_table).values(last_message_at=func.current_timestamp()).where((ChatConversation_table.c.id == bindparam('p0'))),(cid,))
            restore_recipient = (
                conversation
                and not self.find_message_by_client_id(cid, username, client_id)
            )
            self.db.execute_update(
                missing_insert(ChatMessage_table).values(
                    conversation_id=bindparam('p0'),
                    sender=bindparam('p1'),
                    client_id=bindparam('p2'),
                    body=bindparam('p3'),
                    attachment_id=bindparam('p4'),
                    forward_meta=bindparam('p5'),
                    reply_meta=bindparam('p6'),
                    kind=bindparam('p7'),
                    llm_answer=bindparam('p8'),
                ),
                (cid, username, client_id, body, attachment_id, meta, reply, kind, llm_answer),
            )
            row=self.db.execute_query(select(ChatMessage_table.c.id, ChatMessage_table.c.recalled_at, ChatMessage_table.c.body, ChatMessage_table.c.attachment_id, ChatMessage_table.c.forward_meta, ChatMessage_table.c.reply_meta, ChatMessage_table.c.kind).select_from(ChatMessage_table).where(and_(and_((ChatMessage_table.c.conversation_id == bindparam('p0')), (ChatMessage_table.c.sender == bindparam('p1'))), (ChatMessage_table.c.client_id == bindparam('p2')))),(cid,username,client_id)) or []
            if not row: raise RuntimeError("消息保存失败")
            saved=row[0]
            if saved.get("recalled_at"):
                return saved["id"]
            if saved.get("body")!=body or saved.get("attachment_id")!=attachment_id or saved.get("forward_meta")!=meta or saved.get("reply_meta")!=reply:
                raise ValueError("同一会话的客户端消息 ID 已用于其他内容")
            if username == ABAO_USERNAME and saved.get("kind") != kind:
                raise ValueError("同一会话的客户端消息 ID 已用于其他内容")
            mid=saved["id"]
            if attachment_id:
                file_row=file_rows[0]
                self.db.execute_update(missing_insert(ChatAttachment_table).values(conversation_id=bindparam('p0'), message_id=bindparam('p1'), file_id=bindparam('p2'), original_name=bindparam('p3'), media_type=bindparam('p4'), size_bytes=bindparam('p5')),
                    (cid,mid,attachment_id,file_row.get("original_name") or "",file_row.get("media_type") or "",file_row.get("size_bytes") or 0))
            if restore_recipient:
                member = ChatMember_table.c
                self.db.execute_update(update(ChatMember_table).values(is_hidden=0).where(
                    member.conversation_id == cid, member.username != username, member.is_hidden == 1,
                ))
            return mid

    def expired_attachments(self, limit=100):
        limit = min(500, max(1, int(limit)))
        return self.db.execute_query(select(StoredFile_table.c.file_id, StoredFile_table.c.original_name, StoredFile_table.c.media_type, StoredFile_table.c.size_bytes).select_from(StoredFile_table).where(and_((StoredFile_table.c.source == 'microchat'), (StoredFile_table.c.common_download == 0), (wichat_expiry(StoredFile_table) <= func.current_timestamp()))).order_by(wichat_expiry(StoredFile_table).asc(), StoredFile_table.c.file_id.asc()).limit(bindparam('p0')), (limit,)) or []

    @journal("attachment")
    def mark_attachment_expired(self, file_id):
        self.db.execute_update(
            update(ChatAttachment_table).values(
                expired_at=func.coalesce(ChatAttachment_table.c.expired_at, func.current_timestamp()),
            ).where(
                ChatAttachment_table.c.file_id == bindparam('p0'),
            ),
            (file_id,),
        )

    def cleanup_expired_attachments(self, file_storage=None, batch_size=100):
        if file_storage is None:
            from models.files.storage import FileStorageService

            file_storage = FileStorageService(mysql_client=self.db)
        deleted = 0
        while True:
            expired = self.expired_attachments(batch_size)
            if not expired:
                return deleted
            removed = 0
            for row in expired:
                file_id = row["file_id"]
                self.db.execute_update(
                    update(ChatAttachment_table).values(
                        original_name=case(
                            (ChatAttachment_table.c.original_name == '', bindparam('p0')),
                            else_=ChatAttachment_table.c.original_name,
                        ),
                        media_type=case(
                            (ChatAttachment_table.c.media_type == '', bindparam('p1')),
                            else_=ChatAttachment_table.c.media_type,
                        ),
                        size_bytes=case(
                            (ChatAttachment_table.c.size_bytes == 0, bindparam('p2')),
                            else_=ChatAttachment_table.c.size_bytes,
                        ),
                    ).where(
                        ChatAttachment_table.c.file_id == bindparam('p3'),
                    ),
                    (row.get('original_name') or '', row.get('media_type') or '', row.get('size_bytes') or 0, file_id),
                )
                if getattr(self.db, "last_error", None):
                    logger.error("WiChat 附件元数据快照失败，保留原文件: %s", file_id)
                    continue
                try:
                    removed_file = file_storage.delete_file(file_id, is_admin=True)
                except Exception:
                    logger.exception("WiChat 过期附件删除失败: %s", file_id)
                    continue
                if removed_file:
                    self.mark_attachment_expired(file_id)
                    deleted += 1
                    removed += 1
            if removed == 0:
                return deleted

    @journal("avatar")
    def update_avatar(self, username, mode, preset, file_id):
        self.db.execute_update(update(User_table).where(User_table.c.username == bindparam('p3')).values(
            avatar_mode=bindparam('p0'), avatar_preset=bindparam('p1'), avatar_file_id=bindparam('p2')),
            (mode, preset, file_id, username))

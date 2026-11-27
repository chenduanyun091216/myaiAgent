"""Detach a deleted Manager login from the WiChat records that survive it."""

import uuid

from sqlalchemy import delete, exists, or_, select, update

from models.chat.repository import ChatMessage as SessionMessage, ChatSession, UserSession
from models.files.entities import StoredFile
from models.manager.entities import CollectionOwner, User
from models.wichat.abao import ABAO_USERNAME
from models.wichat.entities import (
    AbaoAnnouncement, AbaoAnnouncementRead, AbaoCandidate, AbaoFollowUp, AbaoMemory, AbaoOutbox,
    AbaoPreference, ChatAttachment, ChatConversation, ChatFavorite, ChatFormerUser, ChatHidden,
    ChatMember, ChatMessage, ChatSyncEvent,
)
from models.wichat.sync import enabled, record_sync_event


def detach_account(session, username, *, deleting=False):
    """Run under the sync clock lock and in the same transaction as the account change."""
    members = select(ChatMember.conversation_id).where(ChatMember.username == username)
    authored = select(ChatMessage.conversation_id).where(ChatMessage.sender == username)
    touched = members.union(authored)
    private_collections = select(CollectionOwner.collection_name).where(
        CollectionOwner.owner_username == username,
        CollectionOwner.collection_name.startswith('abao_', autoescape=True),
    )
    private_files = (StoredFile.created_by == username, or_(
        StoredFile.source.in_(('microchat', 'user_avatar')),
        StoredFile.collection_name.startswith('abao_', autoescape=True),
    ))
    assistant_sessions = select(UserSession.session_id).where(
        UserSession.username == username, UserSession.session_id.startswith(f'wichat-{username}-', autoescape=True),
    )
    personal = (ChatFavorite, ChatHidden, ChatSyncEvent, AbaoMemory, AbaoPreference, AbaoCandidate, AbaoFollowUp, AbaoOutbox)
    if not deleting and not session.scalar(select(or_(
        exists(touched), exists(private_collections), exists().where(*private_files), exists(assistant_sessions),
        exists().where(ChatConversation.created_by == username),
        exists().where(AbaoAnnouncement.audience == f'user:{username}'),
        exists().where(AbaoAnnouncementRead.user_id == username),
        *(exists().where(model.username == username) for model in personal),
    ))):
        return set()

    archived = '~wichat-' + uuid.uuid4().hex
    session.add(ChatFormerUser(identity=archived, username=username))
    conversations = list(session.scalars(touched))
    abao_id = session.scalar(select(ChatConversation.id).where(
        ChatConversation.kind == 'direct', ChatConversation.id.in_(members),
        ChatConversation.id.in_(select(ChatMember.conversation_id).where(ChatMember.username == ABAO_USERNAME)),
    ))
    if abao_id:
        message_ids = select(ChatMessage.id).where(ChatMessage.conversation_id == abao_id)
        for model in (ChatFavorite, ChatHidden):
            session.execute(delete(model).where(model.message_id.in_(message_ids)))
        for model in (ChatAttachment, ChatSyncEvent, ChatMessage, ChatMember):
            session.execute(delete(model).where(model.conversation_id == abao_id))
        session.execute(delete(ChatConversation).where(ChatConversation.id == abao_id))

    shared = [cid for cid in conversations if cid != abao_id]
    direct = select(ChatConversation.id).where(ChatConversation.id.in_(shared), ChatConversation.kind == 'direct')
    session.execute(update(ChatMember).where(ChatMember.username == username, ChatMember.conversation_id.in_(direct))
                    .values(username=archived, is_hidden=1))
    session.execute(update(ChatConversation).where(ChatConversation.id.in_(shared), ChatConversation.kind == 'direct')
                    .values(direct_key=None))
    session.execute(update(ChatMessage).where(ChatMessage.sender == username).values(sender=archived))
    session.execute(update(ChatConversation).where(ChatConversation.created_by == username).values(created_by=archived))
    session.execute(delete(ChatMember).where(ChatMember.username == username))
    for model in personal:
        session.execute(delete(model).where(model.username == username))
    session.execute(delete(AbaoAnnouncementRead).where(AbaoAnnouncementRead.user_id == username))
    session.execute(update(AbaoAnnouncement).where(AbaoAnnouncement.audience == f'user:{username}')
                    .values(audience=f'user:{archived}'))
    session.execute(update(StoredFile).where(*private_files).values(created_by=archived))
    session.execute(update(CollectionOwner).where(CollectionOwner.owner_username == username,
                    CollectionOwner.collection_name.startswith('abao_', autoescape=True)).values(owner_username=archived))
    session_ids = list(session.scalars(assistant_sessions))
    if session_ids:
        session.execute(delete(UserSession).where(UserSession.username == username, UserSession.session_id.in_(session_ids)))
        shared_sessions = select(UserSession.session_id).where(UserSession.session_id.in_(session_ids))
        for model in (SessionMessage, ChatSession):
            session.execute(delete(model).where(model.session_id.in_(session_ids), model.session_id.not_in(shared_sessions)))

    if not enabled() or not shared:
        return set()
    recipients = set(session.scalars(select(ChatMember.username).join(User, User.username == ChatMember.username)
                                     .where(ChatMember.conversation_id.in_(shared), User.status == 'approved')))
    record_sync_event(session, recipients, 'account_deleted')
    return recipients

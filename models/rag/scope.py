"""Resolve owner-backed document access from authoritative records."""

import logging
from dataclasses import dataclass

from sqlalchemy import exists, select

from models.knowledge_base.categories import CATEGORY_BY_COLLECTION, LEGACY_COLLECTIONS
from models.manager.entities import CollectionOwner, User
from models.storage.database import get_database
from models.wichat.entities import ChatFormerUser

logger = logging.getLogger(__name__)
PUBLIC_COLLECTIONS = frozenset(CATEGORY_BY_COLLECTION) | frozenset(LEGACY_COLLECTIONS)


ABAO_COLLECTION_PREFIX = "abao_"


def _personal_collection_name(session, username, user_id):
    reused = session.scalar(select(exists().where(ChatFormerUser.username == username)))
    return f"{ABAO_COLLECTION_PREFIX}_id_{user_id}" if reused else f"{ABAO_COLLECTION_PREFIX}{username}"


def personal_collection_name(username):
    with get_database().transaction() as session:
        user_id = session.scalar(select(User.id).where(User.username == username, User.status == 'approved'))
        return _personal_collection_name(session, username, user_id) if user_id is not None else None


@dataclass(frozen=True)
class OwnerScope:
    username: str
    collections: tuple[str, ...]
    status: str


def resolve_owner_scope(username, requested_collections, *, include_public=False):
    """Resolve the readable subset for a username obtained from server authentication."""
    if not username:
        return OwnerScope("", (), "identity_required")
    if isinstance(requested_collections, str):
        requested_collections = [requested_collections]
    names = tuple(dict.fromkeys(
        name for name in (requested_collections or ()) if isinstance(name, str) and name
    ))
    if not names:
        return OwnerScope(username, (), "no_scope")

    try:
        with get_database().transaction() as session:
            approved = session.scalar(select(User.id).where(
                User.username == username, User.status == "approved",
            ))
            allowed = set()
            if approved is not None:
                if include_public:
                    allowed.update(PUBLIC_COLLECTIONS.intersection(names))
                abao_name = (_personal_collection_name(session, username, approved)
                             if any(name.lower().startswith(ABAO_COLLECTION_PREFIX) for name in names) else None)
                private = {name for name in names if not name.lower().startswith(ABAO_COLLECTION_PREFIX)
                           or name == abao_name}
                allowed.update(session.scalars(select(CollectionOwner.collection_name).where(
                    CollectionOwner.owner_username == username,
                    CollectionOwner.collection_name.in_(private - PUBLIC_COLLECTIONS),
                )))
    except Exception:
        logger.exception("读取 RAG 私有集合授权失败")
        return OwnerScope(username, (), "unavailable")
    collections = tuple(name for name in names if name in allowed)
    return OwnerScope(username, collections, "ok" if collections else "no_scope")


def published_knowledge_ids(database, collections):
    """Return the item IDs currently published in each public collection."""
    from models.knowledge_base.entities import KnowledgeItem
    from models.rag.publication import KnowledgePublication

    with database.transaction() as session:
        rows = session.execute(
            select(KnowledgeItem.collection_name, KnowledgeItem.id, KnowledgePublication.revision)
            .outerjoin(KnowledgePublication, KnowledgePublication.item_id == KnowledgeItem.id)
            .where(KnowledgeItem.collection_name.in_(collections), KnowledgeItem.status == "ready")
        ).all()
    published = {name: {} for name in collections}
    for collection, item_id, revision in rows:
        published[collection][item_id] = revision
    return published


def is_published_knowledge_chunk(chunk_id, metadata, item_ids):
    item_id = metadata.get("item_id") if isinstance(metadata, dict) else None
    if not isinstance(item_id, str) or item_id not in item_ids or not isinstance(chunk_id, str):
        return False
    revision = item_ids[item_id]
    if revision != (metadata.get("index_fingerprint") or metadata.get("revision")):
        return False
    prefix = f"kb-{item_id}-{revision}-" if metadata.get("revision") else f"kb-{item_id}-"
    return chunk_id.startswith(prefix) and chunk_id[len(prefix):].isdecimal()


def owned_collection_names(username):
    """Discover registered private collections without synthesizing owners."""
    if not username:
        return []
    try:
        with get_database().transaction() as session:
            return list(session.scalars(select(CollectionOwner.collection_name).where(
                CollectionOwner.owner_username == username,
                CollectionOwner.collection_name.not_in(PUBLIC_COLLECTIONS),
            ).order_by(CollectionOwner.collection_name)))
    except Exception:
        logger.exception("读取 RAG 个人集合列表失败")
        return []

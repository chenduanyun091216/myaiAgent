"""Private semantic recall and bounded Abao memory context."""

import hashlib
import json
import logging

logger = logging.getLogger(__name__)

MEMORY_LIMIT = 4
MEMORY_TOKEN_BUDGET = 1200


class MemoryContext:
    def __init__(self):
        self.text = ''
        self.count = 0

    def add(self, text):
        if self.count >= MEMORY_LIMIT:
            return
        separator = '\n' if self.text else ''
        # UTF-8 bytes give a conservative upper bound for byte-level tokenizers,
        # without downloading a tokenizer in the request path.
        remaining = MEMORY_TOKEN_BUDGET - len((self.text + separator).encode('utf-8'))
        if remaining > 0 and text:
            part = text.encode('utf-8')[:remaining].decode('utf-8', errors='ignore')
            if part:
                self.text += separator + part
                self.count += 1


def parse_topics(raw, source_ids):
    try:
        topics = json.loads(raw)
    except (ValueError, TypeError):
        return []
    if not isinstance(topics, list):
        return []
    result = []
    used = set()
    for topic in topics:
        if not isinstance(topic, dict):
            continue
        text, sources = topic.get('text'), topic.get('sources')
        if not isinstance(text, str) or not text.strip() or not isinstance(sources, list) or not sources:
            continue
        if any(not isinstance(source, str) or source not in source_ids for source in sources):
            continue
        if len(set(sources)) != len(sources) or used.intersection(sources):
            continue
        result.append({'text': text.strip()[:300], 'sources': sources})
        used.update(sources)
    return result


def _owner(username):
    return hashlib.sha256(username.encode('utf-8')).hexdigest()


def _vector_id(item):
    return hashlib.sha256(json.dumps(
        [item['id'], item.get('version', 1), item['content']], ensure_ascii=False,
    ).encode('utf-8')).hexdigest()


def _index_items(db, owner, items):
    ids = list(items)
    if not ids:
        return
    indexed = set(db.collection.get(ids=ids, include=[])['ids'])
    missing = [key for key in ids if key not in indexed]
    if missing:
        # Only embeddings and opaque identifiers belong in Chroma.
        embeddings = db.embed_fn([items[key]['content'] for key in missing])
        db.collection.upsert(ids=missing, embeddings=embeddings,
                             metadatas=[{'owner': owner, 'key': key} for key in missing])


def index_saved_memory(username, item):
    if not item or item.get('status') != 'active':
        return
    try:
        from client.chromadb_client import get_abao_memory_index

        _index_items(get_abao_memory_index(), _owner(username), {_vector_id(item): item})
    except Exception as exc:
        logger.warning('A宝记忆索引暂不可用 error=%s', type(exc).__name__)


def semantic_recall(username, query, items, limit=MEMORY_LIMIT):
    if not items or not query.strip():
        return []
    try:
        from client.chromadb_client import get_abao_memory_index

        db = get_abao_memory_index()
        owner = _owner(username)
        current = {_vector_id(item): item for item in items}
        ids = list(current)
        for offset in range(0, len(ids), 64):
            keys = ids[offset:offset + 64]
            _index_items(db, owner, {key: current[key] for key in keys})
        result = db.collection.query(
            query_embeddings=db.embed_fn([query]),
            where={'$and': [{'owner': owner}, {'key': {'$in': ids}}]},
            n_results=min(len(current), 24), include=['distances'],
        )
        return [current[key] for key, distance in zip(result['ids'][0], result['distances'][0])
                if key in current and distance <= 0.38][:limit]
    except Exception as exc:
        logger.warning('A宝语义召回暂不可用 error=%s', type(exc).__name__)
        return []


async def recall_for_answer(operation, username, query):
    from utils.async_boundary import call_service

    summaries, originals = await operation('answer_memory_snapshot', username)
    indexed = [item for item in originals.values() if item['source_type'] in ('manual', 'wichat')]
    semantic = await call_service(semantic_recall, username, query, summaries + indexed)
    # Embedding/search can take time. Recheck source versions and settings after it returns.
    if semantic:
        latest_summaries, latest = await operation('answer_memory_snapshot', username)
        current = {_vector_id(item) for item in latest_summaries + list(latest.values())}
        semantic = [item for item in semantic if _vector_id(item) in current]
    lexical = await operation('recall_keywords', username, query, MEMORY_LIMIT)
    covered = {key for item in semantic for key in item.get('source_ids', ())}
    seen = set()
    result = []
    for item in semantic + lexical:
        if item['id'] in covered or item['id'] in seen:
            continue
        seen.add(item['id'])
        result.append(item)
    return result[:MEMORY_LIMIT]

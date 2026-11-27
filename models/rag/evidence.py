"""Resolve bounded context from parents of already-authorized child hits."""

from sqlalchemy import select, tuple_

from models.rag.publication import CURRENT_PARENT, KnowledgeParent


def evidence_window(hit, limit):
    """Return bounded context containing the matching window and nearby source text."""
    document = str(hit.get("document") or "")
    start, end = hit.get("rerank_window") or (0, 0)
    if len(document) <= limit:
        return document, False, False
    start = max(0, min(start - max(0, limit - (end - start)) // 2, len(document) - limit))
    end = start + limit
    clipped_start = start > 0 and document[start - 1] not in "。！？\n"
    return document[start:end], clipped_start, end < len(document)


def expand_knowledge_parents(database, hits, published, *, max_chars, max_chunks, ready_vectors=None):
    keys = {}
    matched_chunks = {}
    for index, hit in enumerate(hits):
        metadata = hit.get("metadata") or {}
        item_id, revision, parent_id = (metadata.get(key) for key in ("item_id", "revision", "parent_id"))
        collection = hit.get("collection")
        visible = published.get(collection, {})
        identity = metadata.get("index_fingerprint") or revision
        source = metadata.get("source_file_id")
        if parent_id is None:
            continue
        if item_id in visible and visible[item_id] == identity:
            key = (item_id, revision or CURRENT_PARENT, parent_id)
        elif source in (ready_vectors or {}).get(collection, ()) and metadata.get("source_managed"):
            key = (source, "vector", parent_id)
        else:
            continue
        keys.setdefault(key, index)
        matched_chunks.setdefault(key, set()).add(str(metadata.get("chunk_index")))
    if not keys:
        return hits

    with database.transaction() as session:
        parents = list(session.scalars(select(KnowledgeParent).where(tuple_(
            KnowledgeParent.item_id, KnowledgeParent.revision, KnowledgeParent.parent_id,
        ).in_(keys))))
    result = list(hits)
    remaining = max_chars
    def parent_key(parent):
        return parent.item_id, parent.revision, parent.parent_id

    for parent in sorted(parents, key=lambda row: keys[parent_key(row)]):
        key = parent_key(parent)
        hit_index = keys[key]
        hit = hits[hit_index]
        chunk_index = hit["metadata"].get("chunk_index")
        if not isinstance(chunk_index, int) or remaining <= 0:
            continue
        anchor = str(chunk_index)
        if parent.chunks.get(anchor) != hit["document"]:
            continue
        nearby = sorted(
            (int(index) for index in parent.chunks if index not in matched_chunks[key]),
            key=lambda index: (abs(index - chunk_index), index),
        )[:max_chunks]
        extras = []
        for index in nearby:
            excerpt = parent.chunks[str(index)][:remaining]
            if not excerpt:
                break
            extras.append(excerpt)
            remaining -= len(excerpt)
        if extras:
            result[hit_index] = {**hit, "document": "\n\n".join([hit["document"], *extras])}
    return result

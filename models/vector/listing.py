"""Chroma document browser matching, ordering and pagination; no HTTP dependencies."""

import json


def _created_at(result, index):
    metadatas = result.get('metadatas') or []
    metadata = metadatas[index] if index < len(metadatas) else {}
    try:
        return float(metadata.get('_manager_created_at', 0))
    except (AttributeError, TypeError, ValueError):
        return 0


def _select_documents(result, indexes):
    ids = result.get('ids') or []
    documents = result.get('documents') or []
    metadatas = result.get('metadatas') or []
    return {
        'ids': [ids[index] for index in indexes if index < len(ids)],
        'documents': [documents[index] if index < len(documents) else '' for index in indexes],
        'metadatas': [metadatas[index] if index < len(metadatas) else {} for index in indexes],
    }


def _keyword_match(result, index, query):
    ids = result.get('ids') or []
    documents = result.get('documents') or []
    metadatas = result.get('metadatas') or []
    metadata = metadatas[index] if index < len(metadatas) else {}
    visible_metadata = dict(metadata or {}) if isinstance(metadata, dict) else {}
    visible_metadata.pop('_manager_created_at', None)
    haystack = '\n'.join([
        str(ids[index]) if index < len(ids) else '',
        str(documents[index]) if index < len(documents) else '',
        json.dumps(visible_metadata, ensure_ascii=False, default=str),
    ])
    return query.casefold() in haystack.casefold()


def _first_query_values(result, key):
    values = result.get(key) or []
    return values[0] if values and isinstance(values[0], list) else []


def list_documents(db, search_text, search_mode, requested_page, requested_page_size, max_results=100, *, allowed=None):
    if search_text and search_mode == 'semantic':
        total_documents = db.get_document_count()
        if total_documents:
            query_result = db.query_documents(
                [search_text], min(total_documents, max_results)
            )
            result = {
                key: _first_query_values(query_result, key)
                for key in ('ids', 'documents', 'metadatas')
            }
        else:
            result = {'ids': [], 'documents': [], 'metadatas': []}
        indexes = list(range(len(result.get('ids', []))))
    else:
        result = db.get_all_documents()
        indexes = list(range(len(result.get('ids', []))))
        if search_text:
            indexes = [index for index in indexes if _keyword_match(result, index, search_text)]
        indexes = sorted(
            indexes,
            key=lambda index: _created_at(result, index),
            reverse=True,
        )

    if allowed is not None:
        ids = result.get('ids') or []
        metadatas = result.get('metadatas') or []
        indexes = [index for index in indexes if allowed(
            ids[index], metadatas[index] if index < len(metadatas) else None,
        )]
    total = len(indexes)
    page = requested_page or 1
    page_size = requested_page_size or (total or 1)
    start = (page - 1) * page_size
    return page, page_size, total, _select_documents(result, indexes[start:start + page_size])

"""Remove all index fragments tied to one imported file."""

import hashlib

from chromadb.errors import InvalidCollectionException

from models.rag.index import invalidate_rag_index
from models.rag.vector_sources import revoke_source


def source_import_key(filename, file_hash):
    return hashlib.sha256(f"{filename}\0{file_hash}".encode("utf-8")).hexdigest()


def delete_source_index(file_id, source_file, collection, open_collection):
    revoke_source(file_id)
    try:
        db = open_collection(collection)
    except InvalidCollectionException:
        invalidate_rag_index(collection, required=True)
        return 0
    exact = db.get_documents_by_metadata({"source_file_id": file_id})
    ids = list(exact.get("ids") or [])
    if not ids:
        filename, file_hash = source_file.get("original_name"), source_file.get("sha256")
        matching = db.get_documents_by_metadata({"source_import_key": source_import_key(filename, file_hash)})
        if not matching.get("ids"):
            matching = db.get_documents_by_metadata({
                "$and": [{"source_file": filename}, {"source_hash": file_hash}],
            })
        metadata = matching.get("metadatas") or []
        ids = [chunk_id for index, chunk_id in enumerate(matching.get("ids") or [])
               if index >= len(metadata) or not (metadata[index] or {}).get("source_file_id")]
    db.delete_documents_by_ids(ids)
    invalidate_rag_index(collection, required=True)
    return len(ids)

"""Rollback snapshots and post-write validation for ChromaDB."""

from models.vector.core import _SYNC_BATCH_SIZE, _chunks


class VectorRollbackMixin:
    def _validate_synced_documents(self, chroma, batch, collection_name):
        missing = []
        mismatched = []
        expected = {
            doc_id: (document, metadata)
            for doc_id, document, metadata in zip(batch['ids'], batch['documents'], batch['metadatas'])
        }
        actual = {}
        for id_batch in _chunks(batch['ids']):
            result = chroma.get_documents_by_ids(id_batch)
            ids = result.get("ids") or []
            documents = result.get("documents") or []
            metadatas = result.get("metadatas") or []
            for index, doc_id in enumerate(ids):
                actual[doc_id] = (
                    documents[index] if index < len(documents) else None,
                    metadatas[index] if index < len(metadatas) else None,
                )
        for doc_id, expected_value in expected.items():
            if doc_id not in actual:
                missing.append(doc_id)
            elif actual[doc_id] != expected_value:
                mismatched.append(doc_id)
        if missing:
            preview = ", ".join(missing[:5])
            raise RuntimeError(f"ChromaDB 写入校验失败: collection={collection_name}, missing_ids={preview}")
        if mismatched:
            preview = ", ".join(mismatched[:5])
            raise RuntimeError(f"ChromaDB 写入校验失败: collection={collection_name}, mismatched_ids={preview}")

    def _snapshot_collection(self, chroma, ids=None):
        if ids is None:
            result = chroma.get_all_documents()
            return {
                "ids": result.get("ids") or [],
                "documents": result.get("documents") or [],
                "metadatas": result.get("metadatas") or [],
            }

        snapshot = {"ids": [], "documents": [], "metadatas": []}
        for id_batch in _chunks(ids):
            result = chroma.get_documents_by_ids(id_batch)
            snapshot["ids"].extend(result.get("ids") or [])
            snapshot["documents"].extend(result.get("documents") or [])
            snapshot["metadatas"].extend(result.get("metadatas") or [])
        return snapshot

    def _restore_collection(self, chroma, snapshot):
        chroma.delete_all_documents()
        ids = snapshot.get("ids", [])
        documents = snapshot.get("documents", [])
        metadatas = snapshot.get("metadatas", [])
        for start in range(0, len(ids), _SYNC_BATCH_SIZE):
            chroma.add_documents(
                documents[start:start + _SYNC_BATCH_SIZE],
                ids[start:start + _SYNC_BATCH_SIZE],
                metadatas[start:start + _SYNC_BATCH_SIZE],
            )

    def _restore_upsert(self, chroma, ids, snapshot):
        for id_batch in _chunks(ids):
            chroma.delete_documents_by_ids(id_batch)

        snapshot_ids = snapshot.get("ids", [])
        snapshot_documents = snapshot.get("documents", [])
        snapshot_metadatas = snapshot.get("metadatas", [])
        for start in range(0, len(snapshot_ids), _SYNC_BATCH_SIZE):
            chroma.add_documents(
                snapshot_documents[start:start + _SYNC_BATCH_SIZE],
                snapshot_ids[start:start + _SYNC_BATCH_SIZE],
                snapshot_metadatas[start:start + _SYNC_BATCH_SIZE],
            )


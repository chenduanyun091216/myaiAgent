"""Import source rows into the vector document staging table."""

from models.vector.entities import VectorDocument

import hashlib
import json

from models.exceptions import InvalidRequestException
from models.rag.scope import ABAO_COLLECTION_PREFIX


class VectorImportMixin:
    def import_to_vector_documents(self, data):
        source_sql = self._build_source_sql(data)
        id_field = self._required_name(data, 'id_field')
        collection_field = self._optional_name(data, 'collection_field')
        collection_name = str(data.get('collection_name', '')).strip()
        metadata_fields = self._metadata_fields(data.get('metadata_fields', []))

        document_field = data.get('document_field')
        document_fields = data.get('document_fields')
        if document_field:
            document_fields = [(self._safe_name(str(document_field), 'document_field'), str(document_field))]
        elif document_fields:
            document_fields = self._document_fields(document_fields)
        else:
            raise InvalidRequestException("缺少 document_field 或 document_fields")

        if not collection_name and not collection_field:
            raise InvalidRequestException("缺少 collection_name 或 collection_field")

        rows = self.mysql_client.execute_query(source_sql)
        if rows is None:
            raise InvalidRequestException(self._mysql_error_message("源数据查询失败"))
        if not rows:
            return {"imported": 0, "source_count": 0, "collections": []}

        self._validate_row_fields(
            rows[0],
            [id_field] + [field for field, _ in document_fields] + ([collection_field] if collection_field else []) + list(metadata_fields.values()),
        )
        self._init_table()

        imported = 0
        collections = []
        seen_collections = set()
        for row in rows:
            doc_id = self._required_value(row, id_field, 'id')
            target_collection = collection_name or self._required_value(row, collection_field, 'collection_name')
            document = self._build_document(row, document_fields)
            metadata = {key: row.get(field) for key, field in metadata_fields.items()}

            if source_id := data.get('data_source_id'):
                metadata.update(external_id=doc_id, data_source_id=source_id)
                doc_id = hashlib.sha256(json.dumps([source_id, target_collection, doc_id]).encode()).hexdigest()
            self._validate_target_value(doc_id, 'id')
            self._validate_target_value(target_collection, 'collection_name')
            if target_collection.lower().startswith(ABAO_COLLECTION_PREFIX):
                raise InvalidRequestException('请通过 A宝投喂知识')
            if not document:
                raise InvalidRequestException(f"document 不能为空: id={doc_id}")

            with self.orm.storage.transaction() as session:
                stored = session.get(VectorDocument, doc_id, with_for_update=True)
                if stored is not None and stored.collection_name != target_collection:
                    raise InvalidRequestException(
                        f"文档 id 已属于其他 collection，id 必须全局唯一: {doc_id}"
                    )
                if stored is None:
                    stored = VectorDocument(id=doc_id, collection_name=target_collection)
                    session.add(stored)
                stored.document = document
                stored.metadata_json = json.dumps(metadata, ensure_ascii=False)
            imported += 1
            if target_collection not in seen_collections:
                seen_collections.add(target_collection)
                collections.append(target_collection)

        return {"imported": imported, "source_count": len(rows), "collections": collections}

import os
import threading
import logging

# Chroma 0.5.x reads this setting while importing/initializing its global
# Settings object, so it must be set before importing chromadb.
os.environ["ANONYMIZED_TELEMETRY"] = "false"

import chromadb
from chromadb.utils import embedding_functions
from fastembed import TextEmbedding
from config import config

logger = logging.getLogger(__name__)

_shared_embedding_model = None
_shared_chroma_client = None
_chroma_db_cache = {}
_chroma_cache_lock = threading.Lock()
_ABAO_MEMORY_COLLECTION = 'myai-internal-abao-memory'


class FastEmbedEmbeddingFunction(embedding_functions.EmbeddingFunction):
    """将 fastembed 包装成 ChromaDB 兼容的 EmbeddingFunction"""

    def __init__(self, embedding_model):
        self._model = embedding_model
        self._counting_tokenizer = None
        self._tokenizer_lock = threading.Lock()
        self._embedding_token_limit = None

    def _ensure_counting_tokenizer(self):
        if self._counting_tokenizer is not None:
            return
        with self._tokenizer_lock:
            if self._counting_tokenizer is not None:
                return
            from tokenizers import Tokenizer
            model = self._model.model
            if model.tokenizer is None:
                model.load_onnx_model()
            source = model.tokenizer
            if source is None:
                raise RuntimeError('Embedding tokenizer 初始化失败')
            truncation = source.truncation or {}
            self._embedding_token_limit = max(8, int(truncation.get("max_length", 512)) - 32)
            tokenizer = Tokenizer.from_str(source.to_str())
            tokenizer.no_truncation()
            tokenizer.no_padding()
            self._counting_tokenizer = tokenizer

    @property
    def token_limit(self):
        self._ensure_counting_tokenizer()
        return self._embedding_token_limit

    def token_count(self, text):
        self._ensure_counting_tokenizer()
        return len(self._counting_tokenizer.encode(str(text or "")).ids)

    def __call__(self, input):
        logger.debug("Chroma embedding 开始：documents=%d", len(input))
        embeddings = list(self._model.embed(input))
        logger.debug("Chroma embedding 完成：documents=%d dimensions=%d",
                    len(embeddings), len(embeddings[0]) if embeddings else 0)
        return embeddings


def order_collections(collections, default_name=None):
    """默认 collection 固定排在最前，其余按名称排序，保证 collection 列表顺序稳定。"""
    default_name = default_name or config.CHROMA_COLLECTION_NAME
    return sorted(
        collections,
        key=lambda item: (
            str(item.get("name") or "") != default_name,
            str(item.get("name") or "").casefold(),
        ),
    )


_INTERNAL_COLLECTIONS = {_ABAO_MEMORY_COLLECTION}


class ChromaDBMain:
    def __init__(self, collection_name=config.CHROMA_COLLECTION_NAME, *, existing_only=False, internal=False, get_or_create=False):
        global _shared_chroma_client
        global _shared_embedding_model
        if collection_name in _INTERNAL_COLLECTIONS and not internal:
            raise ValueError("内部集合不可通过公共接口访问")
        self.collection_name = collection_name

        # 初始化 ChromaDB 持久化客户端
        if _shared_chroma_client is None:
            if config.CHROMA_SERVER_HOST:
                _shared_chroma_client = chromadb.HttpClient(
                    host=config.CHROMA_SERVER_HOST, port=config.CHROMA_SERVER_PORT,
                    headers={'Content-Type': 'application/json'},
                )
            else:
                logger.debug("Chroma client 初始化开始：path=%s", config.CHROMA_PERSIST_DIR)
                _shared_chroma_client = chromadb.PersistentClient(path=config.CHROMA_PERSIST_DIR)
                logger.debug("Chroma client 初始化完成：path=%s", config.CHROMA_PERSIST_DIR)
        self.client = _shared_chroma_client

        # 加载 embedding 模型
        if _shared_embedding_model is not None:
            self.embedding_model = _shared_embedding_model
        else:
            os.makedirs(config.EMBEDDING_CACHE_DIR, exist_ok=True)
            logger.debug("Embedding 模型加载开始：model=%s cache_dir=%s",
                        config.EMBEDDING_MODEL, config.EMBEDDING_CACHE_DIR)
            self.embedding_model = TextEmbedding(
                model_name=config.EMBEDDING_MODEL,
                cache_dir=config.EMBEDDING_CACHE_DIR,
            )
            _shared_embedding_model = self.embedding_model
            logger.debug("Embedding 模型加载完成：model=%s", config.EMBEDDING_MODEL)
        self.embed_fn = FastEmbedEmbeddingFunction(self.embedding_model)

        if existing_only:
            self.collection = self.client.get_collection(
                name=self.collection_name, embedding_function=self.embed_fn,
            )
            return

        if get_or_create:
            self.collection = self.client.get_or_create_collection(
                name=self.collection_name, embedding_function=self.embed_fn,
                metadata={"hnsw:space": "cosine"},
            )
            return

        # 创建或获取集合
        try:
            self.collection = self.client.create_collection(
                name=self.collection_name,
                embedding_function=self.embed_fn,
                **({"metadata": {"hnsw:space": "cosine"}} if internal else {}),
            )
        except Exception:
            self.collection = self.client.get_collection(
                name=self.collection_name,
                embedding_function=self.embed_fn,
            )

    def _invalidate_keyword_index(self):
        from models.rag.index import invalidate_rag_index
        invalidate_rag_index(self.collection_name)

    def add_documents(self, documents, ids, metadatas=None):
        logger.debug("Chroma upsert 开始：collection=%s documents=%d",
                    self.collection_name, len(documents))
        if metadatas is None:
            self.collection.upsert(documents=documents, ids=ids)
        else:
            self.collection.upsert(documents=documents, ids=ids, metadatas=metadatas)
        self._invalidate_keyword_index()
        logger.debug("Chroma upsert 完成：collection=%s documents=%d",
                    self.collection_name, len(documents))

    def query_documents(self, query_texts, n_results, *, where=None, embedding_cache=None):
        """向量检索；k 取不到时逐级收敛重试，避免整条向量通道失效。

        collection 反复 upsert 会在 HNSW 索引里堆积软删除条目，索引里能被检索到的
        条目少于请求条数时，hnswlib 直接抛
        "Cannot return the results in a contigious 2D array"（调大 ef 无效，已实测）。
        这里按 k 减半重试，保证检索降级返回而不是整条通道报错（根治需重建 collection）。
        """
        n_results = max(1, int(n_results))
        options = {"where": where} if where else {}
        if embedding_cache is not None:
            key = (id(self.embedding_model), tuple(query_texts))
            if key not in embedding_cache:
                embedding_cache[key] = self.embed_fn(query_texts)
            options["query_embeddings"] = embedding_cache[key]
        try:
            return self._query(query_texts, n_results, **options)
        except RuntimeError as error:
            logger.warning(
                "Chroma 向量查询失败，收敛 n_results 重试: collection=%s n_results=%d error=%s",
                self.collection_name, n_results, error,
            )
        from models.rag.budget import checkpoint

        fallback = n_results
        while fallback > 1:
            checkpoint()
            fallback //= 2
            try:
                return self._query(query_texts, fallback, **options)
            except RuntimeError:
                continue
        empty = [[] for _ in query_texts]
        return {"ids": empty, "documents": empty, "distances": empty, "metadatas": empty}

    def _query(self, query_texts, n_results, *, where=None, query_embeddings=None):
        query = {"query_texts": query_texts} if query_embeddings is None else {"query_embeddings": query_embeddings}
        if where:
            query["where"] = where
        return self.collection.query(
            **query,
            n_results=n_results,
            include=["documents", "distances", "metadatas"],
        )

    def update_documents(self, documents, ids, metadatas):
        self.collection.update(documents=documents, ids=ids, metadatas=metadatas)
        self._invalidate_keyword_index()

    def get_document_count(self):
        return self.collection.count()

    def get_all_documents(self):
        return self.collection.get()

    def get_documents_page(self, limit, offset):
        return self.collection.get(limit=limit, offset=offset)

    def get_documents_by_ids(self, ids):
        if not ids:
            return {"ids": [], "documents": [], "metadatas": []}
        return self.collection.get(ids=ids)

    def get_documents_by_metadata(self, where):
        return self.collection.get(where=where)

    @property
    def embedding_token_limit(self):
        return self.embed_fn.token_limit

    def count_embedding_tokens(self, text):
        return self.embed_fn.token_count(text)

    def delete_all_documents(self):
        result = self.collection.get()
        ids = result.get("ids", [])
        if ids:
            self.collection.delete(ids=ids)
            self._invalidate_keyword_index()

    def get_document_by_id(self, id):
        return self.collection.get(ids=[id])

    def delete_document_by_id(self, id):
        self.collection.delete(ids=[id])
        self._invalidate_keyword_index()

    def delete_documents_by_ids(self, ids):
        if ids:
            self.collection.delete(ids=ids)
            self._invalidate_keyword_index()

    def list_collections_with_counts(self, *, include_internal=False):
        collections = []
        for col in self.client.list_collections():
            name = col.name
            internal = name in _INTERNAL_COLLECTIONS
            if internal and not include_internal:
                continue
            collections.append({
                "name": name,
                "document_count": col.count(),
                **({"internal": True} if internal else {}),
            })
        return order_collections(collections)


def is_internal_collection(name):
    return isinstance(name, str) and name in _INTERNAL_COLLECTIONS


def resolve_collection_name(collection_name, *, allow_internal=False):
    name = collection_name or config.CHROMA_COLLECTION_NAME
    if is_internal_collection(name) and not allow_internal:
        raise ValueError("内部集合不可通过公共接口访问")
    return name


def _get_internal_index(name):
    # A collection may have been removed by an administrator in another worker.
    # Obtain its current handle from Chroma on each use.
    with _chroma_cache_lock:
        return ChromaDBMain(name, internal=True, get_or_create=True)


def get_abao_memory_index():
    return _get_internal_index(_ABAO_MEMORY_COLLECTION)


def get_chroma_db(collection_name=None):
    name = resolve_collection_name(collection_name)
    if name not in _chroma_db_cache:
        with _chroma_cache_lock:
            if name not in _chroma_db_cache:
                _chroma_db_cache[name] = ChromaDBMain(collection_name=name)
    return _chroma_db_cache[name]


def open_existing_chroma_db(collection_name, *, allow_internal=False):
    """Open a named collection without creating it or retaining its handle."""
    if not collection_name:
        raise ValueError("collection_name is required")
    with _chroma_cache_lock:
        return ChromaDBMain(collection_name, existing_only=True, internal=allow_internal)


def delete_chroma_collection(collection_name, *, allow_internal=False):
    name = resolve_collection_name(collection_name, allow_internal=allow_internal)
    db = open_existing_chroma_db(name, allow_internal=True) if is_internal_collection(name) else get_chroma_db(name)
    db.client.delete_collection(name=name)
    db._invalidate_keyword_index()
    with _chroma_cache_lock:
        _chroma_db_cache.pop(name, None)

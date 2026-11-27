"""RAG 关键词索引及其生命周期缓存。

向量查询仍由聊天路由编排；本模块只封装文档分词、BM25 倒排索引和 TTL 缓存，
方便内容变更时统一失效，且保留原 ``chat_router`` 私有符号供现有测试/调用兼容。
"""

import logging
import math
import os
import re
import threading
import time

import jieba

from models.rag.budget import checkpoint, trace_id
from config import config

logger = logging.getLogger(__name__)

_STOPWORDS = {
    "什么", "怎么", "多少", "查询", "查一下", "查查", "请问", "关于", "这个", "那个",
    "哪个", "介绍", "说明", "解释", "报告", "一下", "的", "了", "吗", "呢",
    "吧", "啊", "是", "在", "有", "要", "想", "请", "我们", "你们", "他们", "请帮我",
    "怎样", "如何", "后", "会",
}

_RRF_K = 60
_RAG_BM25_K1 = config.RAG_BM25_K1
_RAG_BM25_B = config.RAG_BM25_B
_RAG_INDEX_TTL = config.RAG_INDEX_TTL
_RAG_INDEX_CACHE_MAX_ENTRIES = config.RAG_INDEX_CACHE_MAX_ENTRIES
_RAG_VECTOR_KEYWORDS = config.RAG_VECTOR_KEYWORDS
_RAG_VECTOR_WEIGHT = config.RAG_VECTOR_WEIGHT
_RAG_KEYWORD_WEIGHT = config.RAG_KEYWORD_WEIGHT
_BM25_METADATA_FIELDS = (
    "title", "source_file", "source", "file_name", "hierarchy_path", "tags", "category",
)


def _is_valid_token(word):
    """文档/查询 token 过滤规则（两侧一致，保留 API/ERP/KPI 等业务缩写）。"""
    if not word or len(word) < 2:
        return False
    if word in _STOPWORDS:
        return False
    if word.isdigit():
        return False
    return True


def _tokenize(text):
    """文档侧 token 化：4 位以上数字串 + jieba 细粒度分词词。"""
    tokens = []
    tokens.extend(re.findall(r'\d{4,}', str(text)))
    for word in jieba.lcut_for_search(str(text)):
        if _is_valid_token(word):
            tokens.append(word.casefold() if word.isascii() else word)
    return tokens


def _extract_keywords(question):
    """从查询文本提取关键词，与 ``_tokenize`` 保持相同粒度。"""
    question = question or ""
    keywords = []
    for m in re.findall(r'\d{4,}', question):
        keywords.append(m)
    for word in jieba.lcut_for_search(question):
        if _is_valid_token(word):
            keywords.append(word.casefold() if word.isascii() else word)
    return list(dict.fromkeys(k for k in keywords if k))


class _InvertedIndex:
    """collection 倒排索引：token -> 文档位置，支撑 BM25 打分。"""

    def __init__(self, documents, metadatas, ids=None):
        self.documents = list(documents or [])
        self.metadatas = list(metadatas or [])
        self.ids = list(ids or [])
        self.doc_lens = []
        self.postings = {}
        for i, doc in enumerate(self.documents):
            if i % 64 == 0:
                checkpoint()
            meta = self.metadatas[i] if i < len(self.metadatas) else None
            text = str(doc or "")
            if isinstance(meta, dict):
                metadata_values = []
                for field in _BM25_METADATA_FIELDS:
                    value = meta.get(field)
                    if isinstance(value, (list, tuple, set)):
                        value = " ".join(str(item) for item in value)
                    value = str(value or "").strip()
                    if value and value not in text:
                        metadata_values.append(value)
                if metadata_values:
                    text += " " + " ".join(metadata_values)
            tokens = _tokenize(text)
            self.doc_lens.append(len(tokens))
            tf = {}
            for tok in tokens:
                tf[tok] = tf.get(tok, 0) + 1
            for tok, cnt in tf.items():
                self.postings.setdefault(tok, {})[i] = cnt
        n = len(self.documents)
        self.avg_doc_len = (sum(self.doc_lens) / n) if n else 0.0

    def bm25_score(self, tokens, k1, b, allowed=None):
        """对一组去重查询 token 计算 BM25 分数，返回 ``{doc_idx: score}``。"""
        n = len(self.documents) if allowed is None else len(allowed)
        if not n:
            return {}
        avg = self.avg_doc_len if allowed is None else sum(self.doc_lens[i] for i in allowed) / n
        if not avg:
            return {}
        scores = {}
        for tok in tokens:
            posting = self.postings.get(tok)
            if not posting:
                continue
            if allowed is not None:
                posting = {i: tf for i, tf in posting.items() if i in allowed}
            df = len(posting)
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            for doc_idx, tf in posting.items():
                dl = self.doc_lens[doc_idx] or 1
                denom = tf + k1 * (1 - b + b * dl / avg)
                scores[doc_idx] = scores.get(doc_idx, 0.0) + idf * (tf * (k1 + 1)) / denom
        return scores


_RAG_INDEX_CACHE = {}
_RAG_INDEX_VERSIONS = {}
_RAG_INDEX_LOCK = threading.Lock()


def _shared_version(collection_name):
    if os.getenv('MYAI_PROCESS_ROLE') not in {'web', 'job'}:
        return None
    try:
        from models.vector.version import get_version
        return get_version(collection_name)
    except Exception:
        logger.exception('读取 RAG 索引版本失败: collection=%s', collection_name)
        return object()  # Never reuse a cached index when the shared revision is unavailable.


def invalidate_rag_index(collection_name=None, *, required=False):
    """Chroma 内容变更后立即失效关键词索引。"""
    if collection_name and os.getenv('MYAI_PROCESS_ROLE') in {'web', 'job'}:
        try:
            from models.vector.version import bump_version
            bump_version(collection_name)
        except Exception:
            logger.exception('推进 RAG 索引版本失败: collection=%s', collection_name)
            if required:
                raise
    with _RAG_INDEX_LOCK:
        if collection_name is None:
            _RAG_INDEX_CACHE.clear()
            _RAG_INDEX_VERSIONS.clear()
        else:
            _RAG_INDEX_CACHE.pop(collection_name, None)
            _RAG_INDEX_VERSIONS.pop(collection_name, None)


def _get_rag_index(db, collection_name):
    """获取 collection 的倒排索引，并回收过期或最久未用条目。"""
    shared_version = _shared_version(collection_name)
    if _RAG_INDEX_CACHE_MAX_ENTRIES == 0:
        cached = _RAG_INDEX_CACHE.get(collection_name)
        if cached and time.time() - cached[0] < _RAG_INDEX_TTL and _RAG_INDEX_VERSIONS.get(collection_name) == shared_version:
            logger.debug("rag stage=bm25_cache trace_id=%s status=hit", trace_id())
            return cached[1]
    with _RAG_INDEX_LOCK:
        checkpoint()
        now = time.time()
        for name, (loaded_at, _) in list(_RAG_INDEX_CACHE.items()):
            if now - loaded_at >= _RAG_INDEX_TTL:
                _RAG_INDEX_CACHE.pop(name, None)
                _RAG_INDEX_VERSIONS.pop(name, None)
        cached = _RAG_INDEX_CACHE.get(collection_name)
        if cached and _RAG_INDEX_VERSIONS.get(collection_name) == shared_version:
            _RAG_INDEX_CACHE.pop(collection_name)
            _RAG_INDEX_CACHE[collection_name] = cached
            logger.debug("rag stage=bm25_cache trace_id=%s status=hit", trace_id())
            return cached[1]
        started = time.perf_counter()
        res = db.get_all_documents()
        index = _InvertedIndex(res.get("documents") or [], res.get("metadatas") or [], res.get("ids") or [])
        _RAG_INDEX_CACHE[collection_name] = (time.time(), index)
        _RAG_INDEX_VERSIONS[collection_name] = shared_version
        while _RAG_INDEX_CACHE_MAX_ENTRIES > 0 and len(_RAG_INDEX_CACHE) > _RAG_INDEX_CACHE_MAX_ENTRIES:
            oldest = next(iter(_RAG_INDEX_CACHE))
            _RAG_INDEX_CACHE.pop(oldest)
            _RAG_INDEX_VERSIONS.pop(oldest, None)
        logger.info("rag stage=bm25_cache trace_id=%s status=rebuilt documents=%d elapsed_ms=%.1f",
                    trace_id(), len(index.documents), (time.perf_counter() - started) * 1000)
        return index

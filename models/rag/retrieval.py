"""Hybrid keyword/vector retrieval and bounded reranking."""

import logging
import re
import time

from config import config
from client.chromadb_client import ChromaDBMain, get_chroma_db
from models.rag.planning import exact_query_anchors, matches_query_anchor
from models.llm.reranker import rerank_documents
from models.rag.budget import RetrievalStopped, checkpoint, trace_id
from models.rag.index import (
    _RAG_BM25_B, _RAG_BM25_K1, _RAG_INDEX_CACHE, _RAG_INDEX_LOCK, _RAG_INDEX_TTL,
    _RAG_KEYWORD_WEIGHT, _RRF_K, _RAG_VECTOR_KEYWORDS, _RAG_VECTOR_WEIGHT,
    _extract_keywords, _get_rag_index,
)

logger = logging.getLogger(__name__)

def _candidate_key(item):
    metadata = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
    collection = str(item.get("collection") or metadata.get("collection") or "")
    record_id = str(item.get("id") or "")
    if collection or record_id:
        return (collection, record_id or (
            str(metadata.get("source_file") or metadata.get("source") or ""),
            str(metadata.get("page") or ""),
            str(metadata.get("hierarchy_path") or ""),
            str(metadata.get("chunk_index") or ""),
            str(item.get("document") or ""),
        ))
    return item.get("document")


def _rrf_merge(ranked_lists):
    """Reciprocal Rank Fusion：多个排序列表按 rank 融合，score = Σ 1/(k+rank+1)。"""
    scores = {}
    for items in ranked_lists:
        for rank, item in enumerate(items):
            key = _candidate_key(item)
            if key is None:
                continue
            scores[key] = scores.get(key, 0.0) + 1.0 / (_RRF_K + rank + 1)
    return scores


def _weighted_channel_rrf(keyword_hits, vector_ranked_lists):
    """按通道加权 RRF；多路向量列表先取平均，避免重复放大语义权重。"""
    keyword_scores = _rrf_merge([keyword_hits]) if keyword_hits else {}
    vector_scores = _rrf_merge(vector_ranked_lists) if vector_ranked_lists else {}
    if vector_ranked_lists:
        vector_count = len(vector_ranked_lists)
        vector_scores = {doc: score / vector_count for doc, score in vector_scores.items()}
    total_weight = _RAG_VECTOR_WEIGHT + _RAG_KEYWORD_WEIGHT
    if total_weight <= 0:
        vector_weight, keyword_weight = 0.7, 0.3
    else:
        vector_weight = _RAG_VECTOR_WEIGHT / total_weight
        keyword_weight = _RAG_KEYWORD_WEIGHT / total_weight
    docs = set(keyword_scores) | set(vector_scores)
    return {
        doc: keyword_weight * keyword_scores.get(doc, 0.0)
        + vector_weight * vector_scores.get(doc, 0.0)
        for doc in docs
    }


def _expand_hierarchical_hits(hits, records):
    """rerank 后对同一目录的多分支命中做有界补全。

    每个层级组限制子块数和总字符数；collection/source/path 共同确定来源，
    同一文件中互不重叠的目录可以分别补全。
    """
    candidates = list(hits or [])
    if not candidates or not records:
        return candidates

    prefix_groups = {}
    for hit in candidates:
        metadata = hit.get("metadata") or {}
        path = str(metadata.get("hierarchy_path") or "").strip()
        if not path:
            continue
        parts = tuple(part for part in path.split(" > ") if part)
        if len(parts) < 2:
            continue
        collection = str(hit.get("collection") or metadata.get("collection") or "")
        source = str(metadata.get("source_file") or metadata.get("source") or "")
        for depth in range(1, len(parts)):
            key = (collection, source, parts[:depth])
            group = prefix_groups.setdefault(key, {"branches": set(), "hits": []})
            group["branches"].add(parts[depth])
            group["hits"].append(hit)

    eligible = [
        (key, group) for key, group in prefix_groups.items()
        if len(group["branches"]) >= 2
    ]
    eligible.sort(key=lambda item: -len(item[0][2]))
    selected = []
    claimed_hits = set()
    for key, group in eligible:
        group_hit_ids = {id(hit) for hit in group["hits"]}
        if group_hit_ids & claimed_hits:
            continue
        selected.append((key, group))
        claimed_hits.update(group_hit_ids)
    if not selected:
        return candidates

    replacements = []
    max_chunks = max(1, int(config.RAG_HIERARCHY_MAX_CHUNKS))
    max_chars = max(1, int(config.RAG_HIERARCHY_MAX_CHARS))
    for (collection, source, prefix), group in selected:
        prefix_text = " > ".join(prefix)
        descendants = [
            record for record in records
            if record.get("collection", "") == collection
            and record["source"] == source
            and record["path"].startswith(prefix_text + " > ")
        ]
        if not descendants:
            continue
        descendants.sort(key=lambda item: item["chunk_index"])
        first_index = min(
            index for index, hit in enumerate(candidates)
            if hit in group["hits"]
        )
        score = max(float(hit.get("score") or 0.0) for hit in group["hits"])
        hit_paths = {
            str((hit.get("metadata") or {}).get("hierarchy_path") or "")
            for hit in group["hits"]
        }
        required = [item for item in descendants if item["path"] in hit_paths]
        remaining = [item for item in descendants if item["path"] not in hit_paths]
        anchors = [item["chunk_index"] for item in required]
        remaining.sort(key=lambda item: min(
            (abs(item["chunk_index"] - anchor) for anchor in anchors), default=0,
        ))
        chosen = (required + remaining)[:max_chunks]
        chosen.sort(key=lambda item: item["chunk_index"])
        per_chunk = max(1, max_chars // max(1, len(chosen)))
        parts = [str(item["document"] or "")[:per_chunk].strip() for item in chosen]
        grouped_document = "\n\n".join(part for part in parts if part)[:max_chars]
        if not grouped_document:
            continue
        child_ids = [str(item.get("id") or "") for item in chosen if item.get("id") is not None]
        grouped = {
            "document": grouped_document,
            "id": f"hierarchy::{collection}::{source}::{prefix_text}",
            "score": score,
            "collection": collection,
            "metadata": {
                "collection": collection,
                "source_file": source,
                "hierarchy_path": prefix_text,
                "hierarchy_expanded": True,
                "child_ids": child_ids,
            },
        }
        rerank_scores = [
            float(hit["rerank_score"]) for hit in group["hits"]
            if hit.get("rerank_score") is not None
        ]
        if rerank_scores:
            grouped["rerank_score"] = max(rerank_scores)
        replacements.append((first_index, group["hits"], grouped))

    if not replacements:
        return candidates
    remove = {id(hit) for _, hits_to_replace, _ in replacements for hit in hits_to_replace}
    result = [hit for hit in candidates if id(hit) not in remove]
    for first_index, hits_to_replace, grouped in sorted(replacements, key=lambda item: item[0], reverse=True):
        remaining_before = sum(1 for hit in candidates[:first_index] if id(hit) not in remove)
        result.insert(remaining_before, grouped)
    return result


def _query_plan(questions, limit):
    anchors = exact_query_anchors(questions[0])
    keywords = list(dict.fromkeys([*anchors, *(term for query in questions for term in _extract_keywords(query))]))
    phrase = []
    if anchors:
        subject = anchors[0]
        tail = questions[0].casefold().partition(subject.casefold())[2]
        tail = re.sub(r"^(?:的|是否|有)", "", tail)
        terms = [term for term in _extract_keywords(tail) if term not in anchors]
        if terms and _RAG_VECTOR_KEYWORDS:
            phrase = [" ".join([*anchors, *terms[:_RAG_VECTOR_KEYWORDS]])]
    return keywords, list(dict.fromkeys([*questions, *phrase]))[:limit]


def retrieve_documents(question, collection_names, top_k=20, stats=None, rerank_enabled=True, llm_top_n=8,
                       query_variants=None, rerank_question=None, db_getter=None, rerank_fn=None, candidate_allowed=None, oversample_collections=(), max_query_variants=5, comparison_targets=(), vector_where=None, embedding_cache=None, precise_queries=False,
                       observe_recall=None):
    """混合检索：BM25 关键词路（倒排索引缓存）+ 多路向量语义检索，RRF 融合。

    - 关键词路用 BM25（k1/b/IDF/长度归一化，见 _InvertedIndex），索引按 collection
      TTL 缓存，不重复全量遍历；向量路始终实时，按「原问题 + 独立改写问题 + 关键词」多路查询，
      每路结果独立参与 RRF（避免不同 query 的 distance 尺度混排）；
    - 返回 [{document, distance, metadata}]；单个 collection 异常不影响其他 collection。
    - stats（可选 dict，由调用方传入，仅写入过程计数，不含任何数据内容）：
        status          "ok" / "skipped"（异常已隔离，不整体失败）
        vector_queries  向量数据库查询次数（query_documents 调用次数）
        keyword_scans   BM25 关键词路扫描的 collection 数
        hits            最终命中条数（仅计数）
        total_ms        本次检索总耗时（毫秒）
    """
    checkpoint()
    db_getter = db_getter or get_chroma_db
    rerank_fn = rerank_fn or rerank_documents
    try:
        top_k = max(1, int(top_k))
    except (TypeError, ValueError):
        top_k = 5
    if isinstance(collection_names, str):
        collection_names = [collection_names]
    if stats is None:
        stats = {}
    stats.setdefault("status", "ok")
    stats.setdefault("vector_queries", 0)
    stats.setdefault("keyword_scans", 0)
    stats.setdefault("hits", 0)
    stats.setdefault("channel_failures", 0)
    _stats_start = time.perf_counter()

    search_questions = list(dict.fromkeys(
        str(item or "").strip() for item in [question, *(query_variants or [])] if str(item or "").strip()
    ))
    if not search_questions:
        search_questions = [str(question or "")]
    if candidate_allowed is not None:
        search_questions = search_questions[:max_query_variants]
    keywords = list(dict.fromkeys(
        keyword for search_question in search_questions for keyword in _extract_keywords(search_question)
    ))
    queries = list(dict.fromkeys(search_questions + keywords[:_RAG_VECTOR_KEYWORDS]))
    anchors = ()
    if precise_queries:
        keywords, queries = _query_plan(search_questions, max_query_variants)
        anchors = exact_query_anchors(search_questions[0])
    keyword_hits = []
    vector_ranked_lists = []
    hierarchy_records = []
    collections_attempted = 0
    channel_successes = 0
    bm25_ms = vector_ms = vector_variants = 0

    for name in collection_names:
        checkpoint()
        if not name:
            continue
        collections_attempted += 1
        try:
            db = db_getter(name)
        except Exception as exc:
            logger.warning("rag stage=open_index trace_id=%s status=failed error_type=%s", trace_id(), type(exc).__name__)
            stats["channel_failures"] += 2
            continue

        checkpoint()
        channel_started = time.perf_counter()
        # 1) 关键词路：倒排索引 BM25（TTL 缓存；向量路始终实时，两者互补）
        try:
            index = _get_rag_index(db, name)
            checkpoint()
            allowed = None
            if candidate_allowed is not None:
                allowed = set()
                for doc_index, (chunk_id, metadata) in enumerate(zip(index.ids, index.metadatas)):
                    if doc_index % 128 == 0:
                        checkpoint()
                    if candidate_allowed(name, chunk_id, metadata):
                        allowed.add(doc_index)
            stats["keyword_scans"] += 1
            if allowed:
                stats["has_visible_corpus"] = True
            channel_successes += 1
            for doc_index, document in enumerate(index.documents if allowed is None else ()):
                metadata = index.metadatas[doc_index] if doc_index < len(index.metadatas) else None
                metadata = metadata if isinstance(metadata, dict) else {}
                path = str(metadata.get("hierarchy_path") or "").strip()
                if path and candidate_allowed is None:
                    hierarchy_records.append({
                        "collection": str(name),
                        "source": str(metadata.get("source_file") or metadata.get("source") or ""),
                        "path": path,
                        "chunk_index": int(metadata.get("chunk_index", doc_index)),
                        "document": str(document or "").strip(),
                        "id": index.ids[doc_index] if doc_index < len(index.ids) else None,
                    })
            if keywords:
                scope = None if allowed is not None and len(allowed) == len(index.documents) else allowed
                scores = index.bm25_score(keywords, _RAG_BM25_K1, _RAG_BM25_B, scope)
                exact = {}
                if anchors and allowed:
                    for doc_idx in sorted(allowed):
                        if doc_idx % 128 == 0:
                            checkpoint()
                        metadata = index.metadatas[doc_idx] or {}
                        searchable = " ".join(str(value or "") for value in (
                            index.documents[doc_idx], metadata.get("title"), metadata.get("equipment_model"),
                        )).casefold()
                        matches = sum(matches_query_anchor(searchable, anchor) for anchor in anchors)
                        if matches:
                            exact[doc_idx] = matches
                            scores.setdefault(doc_idx, 0.0)
                for doc_idx, score in scores.items():
                    keyword_hits.append({
                        **({"_exact_matches": exact.get(doc_idx, 0)} if anchors else {}),
                        "document": index.documents[doc_idx],
                        "id": index.ids[doc_idx] if doc_idx < len(index.ids) else None,
                        "score": score,
                        "metadata": index.metadatas[doc_idx] if doc_idx < len(index.metadatas) else None,
                        "distance": None,
                        "collection": str(name),
                    })
        except RetrievalStopped:
            raise
        except Exception as exc:
            logger.warning("rag stage=bm25 trace_id=%s status=failed error_type=%s", trace_id(), type(exc).__name__)
            stats["channel_failures"] += 1

        bm25_ms += (time.perf_counter() - channel_started) * 1000
        checkpoint()
        channel_started = time.perf_counter()
        # 2) 向量路：整句 + 前 N 个关键词多路查询，每路结果独立参与 RRF
        try:
            if candidate_allowed is not None:
                queries = queries[:max_query_variants]
            vector_variants = max(vector_variants, len(queries))
            stats["vector_queries"] += 1  # 一次 query_documents 调用 = 查了一次向量库
            vector_limit = max(top_k, min(top_k * 3, 300)) if name in oversample_collections else top_k
            options = {}
            if isinstance(db, ChromaDBMain) and (embedding_cache is not None or vector_where):
                options = {"where": vector_where, "embedding_cache": embedding_cache}
            results = db.query_documents(queries, vector_limit, **options)
            channel_successes += 1
            all_documents = results.get("documents") or []
            all_distances = results.get("distances") or []
            all_metadatas = results.get("metadatas") or []
            all_ids = results.get("ids") or []
            for qi, q_docs in enumerate(all_documents):
                q_distances = all_distances[qi] if qi < len(all_distances) else []
                q_metadatas = all_metadatas[qi] if qi < len(all_metadatas) else []
                q_ids = all_ids[qi] if qi < len(all_ids) else []
                ranked = []
                for i, doc in enumerate(q_docs or []):
                    if not doc:
                        continue
                    chunk_id = q_ids[i] if i < len(q_ids) else None
                    metadata = q_metadatas[i] if i < len(q_metadatas) else None
                    if candidate_allowed is not None and not candidate_allowed(name, chunk_id, metadata):
                        continue
                    ranked.append({
                        "document": doc,
                        "id": chunk_id,
                        "distance": float(q_distances[i]) if i < len(q_distances) else None,
                        "metadata": metadata,
                        "score": 0,
                        "collection": str(name),
                    })
                ranked.sort(key=lambda h: h["distance"] if h["distance"] is not None else float("inf"))
                if ranked:
                    vector_ranked_lists.append(ranked[:top_k] if name in oversample_collections else ranked)
        except RetrievalStopped:
            raise
        except Exception as exc:
            logger.warning("rag stage=vector trace_id=%s status=failed error_type=%s", trace_id(), type(exc).__name__)
            stats["channel_failures"] += 1
        vector_ms += (time.perf_counter() - channel_started) * 1000

    checkpoint()
    # BM25 关键词按分数降序 + 每路向量按距离升序，先按通道聚合，再做加权 RRF
    keyword_hits.sort(key=lambda h: (h.get("_exact_matches", 0), h["score"]), reverse=True)
    rrf_scores = _weighted_channel_rrf(keyword_hits, vector_ranked_lists)

    merged = {}
    for h in keyword_hits:
        merged.setdefault(_candidate_key(h), h)
    for lst in vector_ranked_lists:
        for h in lst:
            merged.setdefault(_candidate_key(h), h)
    ordered = sorted(merged.values(), key=lambda h: -rrf_scores.get(_candidate_key(h), 0.0))

    # 为 BM25 精确命中保留 25% 候选位，再按融合排序补齐。否则 70/30 加权下，
    # 纯关键词第一名也会低于大量纯向量候选，导致精确实体在 rerank 前被截掉。
    final = []
    seen = set()
    lexical_quota = min(len(keyword_hits), max(1, top_k // 4)) if keyword_hits else 0
    for h in keyword_hits[:lexical_quota]:
        key = _candidate_key(h)
        if h.get("document") and key not in seen:
            seen.add(key)
            final.append({**h, "score": rrf_scores.get(key, 0.0)})
    if comparison_targets and len(final) < top_k:
        from models.rag.planning import comparison_evidence

        represented = comparison_evidence(comparison_targets, final)
        available = comparison_evidence(comparison_targets, ordered)
        for covered, candidates in zip(represented, available):
            if covered or not candidates or len(final) >= top_k:
                continue
            hit = ordered[candidates[0] - 1]
            key = _candidate_key(hit)
            if key not in seen:
                seen.add(key)
                final.append({**hit, "score": rrf_scores.get(key, 0.0)})
    for h in ordered:
        if len(final) >= top_k:
            break
        key = _candidate_key(h)
        if not h.get("document") or key in seen:
            continue
        seen.add(key)
        final.append({**h, "score": rrf_scores.get(key, 0.0)})
        if len(final) >= top_k:
            break
    returned = final[:top_k]
    stats["recall_hits"] = len(returned)
    if observe_recall is not None:
        observe_recall(tuple((hit["collection"], hit["id"]) for hit in returned))
    checkpoint()
    rerank_started = time.perf_counter()
    returned = finalize_rag_hits(
        rerank_question or search_questions[-1], returned, rerank_enabled, llm_top_n, stats, rerank_fn
    )
    rerank_ms = (time.perf_counter() - rerank_started) * 1000
    checkpoint()
    returned = _expand_hierarchical_hits(returned, hierarchy_records)
    stats["query_variants"] = len(search_questions)
    if precise_queries:
        stats.update(bm25_candidates=len(keyword_hits), vector_candidates=sum(map(len, vector_ranked_lists)),
                     vector_variants=vector_variants, bm25_ms=round(bm25_ms), vector_ms=round(vector_ms))
    stats["hits"] = len(returned)
    stats["status"] = (
        "failed" if collections_attempted == 0 or channel_successes == 0
        else "partial" if stats["channel_failures"] or stats.get("rerank_status") == "failed"
        else "ok"
    )
    stats["total_ms"] = round((time.perf_counter() - _stats_start) * 1000)
    logger.info(
        "rag stage=recall trace_id=%s status=%s collections=%d vector_variants=%d "
        "bm25_hits=%d vector_hits=%d fused_hits=%d channel_failures=%d "
        "bm25_ms=%.1f vector_ms=%.1f rerank=%s rerank_ms=%.1f hits=%d total_ms=%d",
        trace_id(), stats["status"], collections_attempted, vector_variants,
        len(keyword_hits), sum(map(len, vector_ranked_lists)), stats["recall_hits"],
        stats["channel_failures"], bm25_ms, vector_ms, stats.get("rerank_status", "unknown"),
        rerank_ms, len(returned), stats["total_ms"],
    )
    return returned


def finalize_rag_hits(question, hits, rerank_enabled, llm_top_n, stats=None, rerank_fn=None):
    """Apply optional ONNX reranking and always enforce the final LLM document budget."""
    candidates = list(hits or [])
    stats = stats if stats is not None else {}
    rerank_fn = rerank_fn or rerank_documents
    try:
        top_n = max(1, int(llm_top_n))
    except (TypeError, ValueError):
        top_n = 5
    if not rerank_enabled:
        result = candidates[:top_n]
        stats["rerank_status"] = "disabled"
        stats["rerank_candidates"] = len(candidates)
        stats["rerank_output"] = len(result)
        return result
    try:
        return rerank_fn(question, candidates, top_n, stats)
    except RetrievalStopped:
        raise
    except Exception as exc:
        logger.error("rag stage=rerank trace_id=%s status=fallback error_type=%s", trace_id(), type(exc).__name__)
        result = candidates[:top_n]
        stats["rerank_status"] = "failed"
        stats["rerank_candidates"] = len(candidates)
        stats["rerank_output"] = len(result)
        return result



"""CPU-only ONNX INT8 reranker with lazy, single-process model loading."""

import logging
import json
import os
import threading
import time

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

from models.rag.budget import checkpoint
from config import config

logger = logging.getLogger(__name__)

_instance = None
_instance_lock = threading.Lock()
_inference_slots = threading.BoundedSemaphore(max(1, config.RERANK_MAX_CONCURRENCY))


def _load_min_score():
    raw = str(config.RERANK_MIN_SCORE or "").strip()
    if raw:
        return float(raw)
    path = str(config.RERANK_CALIBRATION_FILE or "").strip()
    if not path:
        return None
    if not os.path.isabs(path):
        path = os.path.join(config.RERANK_MODEL_DIR, path)
    try:
        with open(path, "r", encoding="utf-8") as file:
            calibration = json.load(file)
        if calibration.get("model_file") != config.RERANK_MODEL_FILE:
            logger.warning("rerank calibration model mismatch: %s", path)
            return None
        manifest_path = os.path.join(config.RERANK_MODEL_DIR, "manifest.json")
        with open(manifest_path, "r", encoding="utf-8") as file:
            manifest = json.load(file)
        if calibration.get("model_sha256") != manifest.get("model_sha256"):
            logger.warning("rerank calibration hash mismatch: %s", path)
            return None
        return float(calibration["min_score"])
    except FileNotFoundError:
        return None
    except (KeyError, TypeError, ValueError, OSError, json.JSONDecodeError):
        logger.warning("invalid rerank calibration: %s", path, exc_info=True)
        return None


class OnnxReranker:
    def __init__(self):
        model_path = os.path.join(config.RERANK_MODEL_DIR, config.RERANK_MODEL_FILE)
        tokenizer_path = os.path.join(config.RERANK_MODEL_DIR, "tokenizer.json")
        if not os.path.isfile(model_path):
            raise FileNotFoundError(f"rerank model not found: {model_path}")
        if not os.path.isfile(tokenizer_path):
            raise FileNotFoundError(f"rerank tokenizer not found: {tokenizer_path}")

        options = ort.SessionOptions()
        options.intra_op_num_threads = max(1, config.RERANK_INTRA_OP_THREADS)
        options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        self.session = ort.InferenceSession(model_path, sess_options=options, providers=["CPUExecutionProvider"])
        self.input_names = {item.name for item in self.session.get_inputs()}
        self.tokenizer = Tokenizer.from_file(tokenizer_path)
        self.tokenizer.enable_truncation(max_length=max(8, config.RERANK_MAX_LENGTH), strategy="longest_first")
        self.tokenizer.enable_padding(pad_id=1, pad_token="<pad>")

    def score(self, question, documents):
        scores = []
        batch_size = max(1, config.RERANK_BATCH_SIZE)
        for start in range(0, len(documents), batch_size):
            checkpoint()
            batch = documents[start:start + batch_size]
            encodings = self.tokenizer.encode_batch([(question, document) for document in batch])
            inputs = {
                "input_ids": np.asarray([item.ids for item in encodings], dtype=np.int64),
                "attention_mask": np.asarray([item.attention_mask for item in encodings], dtype=np.int64),
            }
            if "token_type_ids" in self.input_names:
                inputs["token_type_ids"] = np.asarray([item.type_ids for item in encodings], dtype=np.int64)
            inputs = {name: value for name, value in inputs.items() if name in self.input_names}
            logits = self.session.run(None, inputs)[0]
            scores.extend(float(value) for value in np.asarray(logits).reshape(-1))
        return scores


def _get_reranker():
    global _instance
    if _instance is None:
        with _instance_lock:
            if _instance is None:
                _instance = OnnxReranker()
    return _instance


def _document_windows(document):
    """Split a long document into overlapping character windows for pair scoring."""
    text = str(document or "")
    window_size = max(1, config.RERANK_WINDOW_CHARS)
    if len(text) <= window_size:
        return [text]
    overlap = min(max(0, config.RERANK_WINDOW_OVERLAP), window_size - 1)
    step = window_size - overlap
    return [text[start:start + window_size] for start in range(0, len(text), step)]


def rerank_documents(question, hits, top_n, stats=None, *, apply_acceptance_threshold=True):
    """Rerank RRF candidates; long documents use max-overlap-window scores."""
    candidates = list(hits or [])
    if not candidates:
        return []
    started = time.perf_counter()
    windows = []
    window_locations = []
    stride = max(1, config.RERANK_WINDOW_CHARS - max(0, config.RERANK_WINDOW_OVERLAP))
    for index, item in enumerate(candidates):
        for position, window in enumerate(_document_windows(item.get("document") or "")):
            windows.append(window)
            start = position * stride
            window_locations.append((index, start, start + len(window)))
    with _inference_slots:
        scores = _get_reranker().score(
            str(question or ""),
            windows,
        )
    if len(scores) != len(windows):
        raise RuntimeError(f"rerank score count mismatch: {len(scores)} != {len(windows)}")
    best_scores = [float("-inf")] * len(candidates)
    best_windows = [(0, 0)] * len(candidates)
    for (owner, start, end), score in zip(window_locations, scores):
        if score > best_scores[owner]:
            best_scores[owner] = score
            best_windows[owner] = (start, end)
    ranked = [({**item, "rerank_score": best_scores[index], "rerank_window": best_windows[index]}, index)
              for index, item in enumerate(candidates)]
    ranked.sort(key=lambda pair: (-pair[0]["rerank_score"], pair[1]))
    min_score = _load_min_score() if apply_acceptance_threshold else None
    accepted = [item for item, _index in ranked if min_score is None or item["rerank_score"] >= min_score]
    result = accepted[:top_n]
    if stats is not None:
        stats["rerank_status"] = "ok"
        stats["rerank_candidates"] = len(candidates)
        stats["rerank_windows"] = len(windows)
        stats["rerank_output"] = len(result)
        stats["rerank_rejected"] = len(candidates) - len(accepted)
        stats["rerank_acceptance"] = "calibrated" if min_score is not None else "uncalibrated"
        stats["answerable"] = bool(result)
        stats["rerank_ms"] = round((time.perf_counter() - started) * 1000)
    return result

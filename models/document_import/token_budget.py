"""Embedding token-budget enforcement for prepared records."""

from models.exceptions import InvalidRequestException
from models.document_import.semantic import _text
from models.document_import.limits import check_chunk_count, check_records

def _preferred_token_cut(text, limit):
    minimum = max(1, int(limit * 0.6))
    window = text[:limit]
    for separator in ("\n\n", "\n", "。", "．", ".", "！", "!", "？", "?", "；", ";", "，", "、", ",", " "):
        position = window.rfind(separator, minimum)
        if position >= minimum:
            return position + len(separator)
    return limit


def _token_bounded_chunks(body, prefix, token_count, max_tokens, overlap):
    if token_count(prefix) >= max_tokens:
        first_line = prefix.splitlines()[0]
        if token_count(first_line) >= max_tokens:
            raise InvalidRequestException("文件名上下文超过 embedding token 上限")
        prefix = first_line
    chunks = []
    start = 0
    while start < len(body):
        low, high = start + 1, len(body)
        best = start
        while low <= high:
            middle = (low + high) // 2
            candidate = prefix + "\n\n" + body[start:middle].strip()
            if token_count(candidate) <= max_tokens:
                best = middle
                low = middle + 1
            else:
                high = middle - 1
        if best <= start:
            raise InvalidRequestException("document 无法在 embedding token 上限内完成切分")
        end = len(body) if best == len(body) else start + _preferred_token_cut(body[start:best], best - start)
        chunk = body[start:end].strip()
        if chunk:
            check_chunk_count(len(chunks) + 1)
            chunks.append((prefix + "\n\n" + chunk).strip())
        if end >= len(body):
            break
        next_start = max(start + 1, end - overlap)
        while next_start < end and body[next_start].isspace():
            next_start += 1
        start = next_start
    return chunks


def fit_prepared_records_to_token_limit(records, token_count, max_tokens, overlap):
    """限制最终写入 embedding 的完整 document token 数，并在拆分后重复上下文。"""
    check_records(records)
    result = []
    for record in records:
        document = _text(record.get("document"))
        if token_count(document) <= max_tokens:
            check_chunk_count(len(result) + 1)
            result.append(record)
            continue
        prefix, separator, body = document.partition("\n\n")
        if not separator or not body:
            prefix, body = "", document
        parts = _token_bounded_chunks(body, prefix, token_count, max_tokens, overlap)
        for part_index, part in enumerate(parts, 1):
            check_chunk_count(len(result) + 1)
            item = dict(record, document=part, metadata=dict(record.get("metadata") or {}))
            item["metadata"]["token_part"] = part_index
            result.append(item)
    for index, record in enumerate(result):
        record["metadata"]["chunk_index"] = index
    return result


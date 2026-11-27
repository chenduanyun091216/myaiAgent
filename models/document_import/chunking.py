"""Compatibility facade for semantic chunking and token budgeting."""

from models.document_import.semantic import (
    CHUNK_OVERLAP,
    CHUNK_SIZE,
    TEXT_EXTENSIONS,
    _is_heading,
    _recursive_chunks,
    _text,
    split_records,
)
from models.document_import.token_budget import fit_prepared_records_to_token_limit


def split_text(text, size=CHUNK_SIZE, overlap=CHUNK_OVERLAP, filename=""):
    """Return document strings while preserving semantic section boundaries."""
    return [record["document"] for record in split_records(text, size, overlap, filename)]

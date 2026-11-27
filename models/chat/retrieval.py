"""Compatibility import for the shared retrieval kernel."""
import sys

from models.rag import retrieval

# Preserve dependency injection through the old module path.
sys.modules[__name__] = retrieval

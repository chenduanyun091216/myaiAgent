"""Compatibility import for the shared keyword index."""
import sys

from models.rag import index

# Preserve module identity for legacy cache access and monkeypatches.
sys.modules[__name__] = index

"""Indexing: the index builds, their health, and retrieval over them."""
import importlib

# Loaded on first use, so ``from nl2sql import IndexProgress`` loads neither numpy nor langchain.
_EXPORTS = {
    "nl2sql.indexing.facade": ("IndexAPI",),
    "nl2sql.indexing.orchestrator": ("IndexingOrchestrator",),
    "nl2sql.indexing.rebuild": ("rebuild_index",),
    "nl2sql.indexing.retrieval": ("CURATED_TYPE", "Retriever", "namespace_for"),
}
_LAZY = {name: module for module, names in _EXPORTS.items() for name in names}


def __getattr__(name):
    if name in _LAZY:
        return getattr(importlib.import_module(_LAZY[name]), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = list(_LAZY)

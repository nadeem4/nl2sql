"""Datasource management and configuration. Adapters are found through ``nl2sql.registry``."""
import importlib

# Loaded on first use, so ``from nl2sql import DatasourceInfo`` loads neither the config nor the registry.
_EXPORTS = {
    "nl2sql.datasources.facade": ("DatasourcesAPI",),
    "nl2sql.datasources.registry": ("DatasourceRegistry", "close_adapter", "with_index_scope"),
    "nl2sql.datasources.models": ("DatasourceConfig", "DatasourceInfo", "ConnectionConfig", "matches_table"),
    "nl2sql.datasources.protocols": ("DatasourceAdapter",),
    "nl2sql_sdk.contracts": ("AdapterRequest", "ResultFrame"),
    "nl2sql_sdk.capabilities": ("DatasourceCapability",),
}
_LAZY = {name: module for module, names in _EXPORTS.items() for name in names}


def __getattr__(name):
    if name in _LAZY:
        return getattr(importlib.import_module(_LAZY[name]), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = list(_LAZY)

"""The schema models (from the SDK), the structural fingerprint, the snapshots and the drift between them."""
import importlib

from nl2sql_sdk.schema import (
    TableRef,
    ColumnStatistics,
    ColumnMetadata,
    ColumnContract,
    ForeignKeyContract,
    TableContract,
    TableMetadata,
    SchemaContract,
    SchemaMetadata,
    SchemaSnapshot,
)
from .fingerprint import generate_schema_fingerprint

# Loaded on first use, so the storage layer's fingerprint import does not load the drift check.
_EXPORTS = {
    "nl2sql.schema.diff": ("diff_contracts",),
    "nl2sql.schema.drift": ("DriftReport", "SchemaVersionInfo", "check_drift", "publish_drift", "schema_versions",
                            "stored_diff"),
    "nl2sql.schema.store": ("SnapshotStore",),
    "nl2sql.schema.view": ("schema_view",),
}
_LAZY = {name: module for module, names in _EXPORTS.items() for name in names}


def __getattr__(name):
    if name in _LAZY:
        return getattr(importlib.import_module(_LAZY[name]), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "TableRef",
    "ColumnStatistics",
    "ColumnMetadata",
    "ColumnContract",
    "ForeignKeyContract",
    "TableContract",
    "TableMetadata",
    "SchemaContract",
    "SchemaMetadata",
    "SchemaSnapshot",
    "generate_schema_fingerprint",
    *_LAZY,
]

"""Curated answers: the verified queries and metrics a person wrote, their checks and their file.

* :mod:`facade` -- ``engine.curated``.
* :mod:`models` -- the shape of ``curated.yaml`` and the SQL checks.
* :mod:`file` -- the curated section's own file and its canonical writer.

Loading a config imports :mod:`models` and nothing else here.
"""
import importlib

_EXPORTS = {
    "nl2sql.curated.facade": ("CuratedAPI",),
    "nl2sql.curated.file": ("curated_path", "file_sha256", "loaded_sha256", "write_curated"),
    "nl2sql.curated.models": ("CuratedDatasource", "CuratedSqlError", "ParamSpec", "VerifiedQuery",
                              "check_curated", "check_curated_queries",
                              "fill_question", "inspect_verified_sql"),
}
_LAZY = {name: module for module, names in _EXPORTS.items() for name in names}


def __getattr__(name):
    if name in _LAZY:
        return getattr(importlib.import_module(_LAZY[name]), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = list(_LAZY)

"""The schema profiler: join candidates, column roles and (on request) drafted descriptions, as proposals.

``models`` holds the report; ``joins``, ``roles`` and
``run`` are the report side (drafted descriptions are in ``drafts``) and are imported only where they are used.
"""
import importlib

_EXPORTS = {
    "nl2sql.profiler.models": ("ProfileReport",),
    "nl2sql.profiler.roles": ("find_roles",),
    "nl2sql.profiler.run": ("profile",),
}
_LAZY = {name: module for module, names in _EXPORTS.items() for name in names}


def __getattr__(name):
    if name in _LAZY:
        return getattr(importlib.import_module(_LAZY[name]), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = list(_LAZY)

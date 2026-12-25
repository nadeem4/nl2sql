"""Who may read what: ``UserContext``, ``PolicyEngine`` and the ``Scope`` every access decision asks.

Nothing outside this package matches a policy pattern.
"""
import importlib

from nl2sql_sdk.policy import UserContext
from .patterns import matching_datasources, parse_pattern, patterns_matching
from .scope import PolicyEngine, Scope, default_schema

_EXPORTS = {
    "nl2sql.policies.check": ("build_check",),
    "nl2sql.policies.cost": ("build_cost_guard", "take_record"),
}
_LAZY = {name: module for module, names in _EXPORTS.items() for name in names}


def __getattr__(name):
    if name in _LAZY:
        return getattr(importlib.import_module(_LAZY[name]), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = ["UserContext", "PolicyEngine", "Scope", "default_schema", "matching_datasources", "parse_pattern",
           "patterns_matching", *_LAZY]

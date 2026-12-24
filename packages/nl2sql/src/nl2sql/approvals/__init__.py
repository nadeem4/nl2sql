"""Approvals: the shapes a run asks a person with, and the stored requests and grants (``engine.approvals``)."""
import importlib

_EXPORTS = {
    "nl2sql.approvals.facade": ("Approvals",),
    "nl2sql.approvals.models": ("Approval", "ApprovalRecord", "ApprovalRequest", "VerifiedRef", "approval_problem",
                                "request_problem"),
    "nl2sql.approvals.store": ("ApprovalStore",),
}
_LAZY = {name: module for module, names in _EXPORTS.items() for name in names}


def __getattr__(name):
    if name in _LAZY:
        return getattr(importlib.import_module(_LAZY[name]), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = list(_LAZY)

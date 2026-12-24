"""Clarify instead of guess.

``models`` holds the request, its options and the caller's choice; the
clarifier node and the re-ask use them.
"""
import importlib

from nl2sql.clarify.models import ClarificationChoice, ClarificationRequest

_EXPORTS = {
    "nl2sql.clarify.models": ("ClarificationOption",),
    "nl2sql.clarify.choice": ("choice_problem", "choice_proposal", "pinned_from_choice"),
}
_LAZY = {name: module for module, names in _EXPORTS.items() for name in names}


def __getattr__(name):
    if name in _LAZY:
        return getattr(importlib.import_module(_LAZY[name]), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = ["ClarificationChoice", "ClarificationRequest", *_LAZY]

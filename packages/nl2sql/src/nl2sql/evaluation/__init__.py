"""Evals: suites of cases, scored by registered scorers, run through ``engine.evals``.

``facade`` is ``engine.evals``, ``suite`` the case format,
``run`` the modes, ``scorers`` the interface and the built-ins, ``report`` the
scoring of a run, ``regenerate`` the expected rows and ``gold_llm`` the fake
LLM mode ``plans`` runs on. Nothing here is imported by the runtime at module
scope: answering a question never loads it.
"""

import importlib

_EXPORTS = {
    "nl2sql.evaluation.suite": ("EvalCase", "check_target", "write_suite"),
}
_LAZY = {name: module for module, names in _EXPORTS.items() for name in names}


def __getattr__(name):
    if name in _LAZY:
        return getattr(importlib.import_module(_LAZY[name]), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = list(_LAZY)

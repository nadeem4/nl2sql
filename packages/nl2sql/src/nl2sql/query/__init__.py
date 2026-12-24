"""Questions and their results: what a run returns, how it is built from the pipeline's state, and the classes
behind ``NL2SQL.run_query`` and ``engine.results``."""
import importlib

_EXPORTS = {
    "nl2sql.query.models": ("AnswerSource", "QueryResult", "RowSample", "SubQueryResult"),
    "nl2sql.query.result": ("result_from_state", "results_withheld", "tables_read"),
    "nl2sql.query.facade": ("QueryAPI", "ResultsAPI"),
}
_LAZY = {name: module for module, names in _EXPORTS.items() for name in names}


def __getattr__(name):
    if name in _LAZY:
        return getattr(importlib.import_module(_LAZY[name]), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = list(_LAZY)

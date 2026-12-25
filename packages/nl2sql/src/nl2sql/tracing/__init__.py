"""Run traces: record every node of a run, write it as one file, and replay it offline.

* :mod:`nl2sql.tracing.facade` -- ``engine.traces``.
* :mod:`nl2sql.tracing.recorder` -- the callback that records a run.
* :mod:`nl2sql.tracing.trace` -- assembles the document and writes it per ``TRACE_MODE``.
* :mod:`nl2sql.tracing.document` -- JSON conversion, redaction, capping, file naming.
* :mod:`nl2sql.tracing.replay` -- re-runs a trace feeding back the recorded LLM responses.
"""

import importlib

_EXPORTS = {
    "nl2sql.tracing.document": ("TRUNCATED", "find_trace", "load_trace", "validate_trace_id", "write_trace"),
    "nl2sql.tracing.facade": ("TracesAPI",),
    "nl2sql.tracing.recorder": ("TraceRecorder", "sub_query_from"),
    "nl2sql.tracing.trace": ("collect_secrets", "engine_info", "redact_for", "write_run_trace"),
}
_LAZY = {name: module for module, names in _EXPORTS.items() for name in names}


def __getattr__(name):
    if name in _LAZY:
        return getattr(importlib.import_module(_LAZY[name]), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = list(_LAZY)

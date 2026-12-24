"""Charts: the spec a result is drawn from."""
import importlib

_EXPORTS = {
    "nl2sql.charts.spec": ("ChartSpec", "ColumnKind"),
    "nl2sql.charts.choose": ("choose_chart",),
    "nl2sql.charts.diagram": ("schema_diagram",),
}
_LAZY = {name: module for module, names in _EXPORTS.items() for name in names}


def __getattr__(name):
    if name in _LAZY:
        return getattr(importlib.import_module(_LAZY[name]), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = list(_LAZY)

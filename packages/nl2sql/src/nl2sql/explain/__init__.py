"""Why this answer: the run's plan in plain English, with no model call.

``models`` holds the shapes ``QueryResult.explanation`` carries; ``render``
(with ``phrases``) builds them and is imported only where it is used, when a
run's result is assembled, so ``import nl2sql`` never loads it.
"""
from nl2sql.explain.models import ExplainedStep, Explanation

_RENDER = ("explain_plan", "explain_state")


def __getattr__(name):
    if name in _RENDER:
        from nl2sql.explain import render

        return getattr(render, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = ["ExplainedStep", "Explanation", *_RENDER]

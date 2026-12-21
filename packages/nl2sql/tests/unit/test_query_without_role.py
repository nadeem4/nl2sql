"""A question asked through the SDK with no ``user_context`` runs, it does not crash.

``NL2SQL.run_query`` defaults ``user_context`` to None and passed it straight to
``GraphState``, whose field is a ``UserContext``: pydantic raised before the
graph started. No role now means an empty ``UserContext``, the same state a run
starts from when the field is left out, so RBAC sees a caller with no roles
exactly as it already did. No authorisation decision changes.
"""
from __future__ import annotations

import pytest

from nl2sql import NL2SQL, QueryResult, UserContext
from nl2sql.pipeline import runtime
from nl2sql.testing.runtime import fake_runtime


class _FakeGraph:
    def __init__(self):
        self.states = []

    def invoke(self, state, config=None):
        self.states.append(state)
        return {"final_answer": "ok"}


def _engine(monkeypatch):
    graph = _FakeGraph()
    monkeypatch.setattr(runtime, "build_graph", lambda ctx, execute=True: graph)
    engine = NL2SQL.__new__(NL2SQL)
    engine._runtime = fake_runtime()
    return engine, graph


@pytest.mark.parametrize("given, expected", [(None, UserContext().model_dump()),
                                             (UserContext(roles=["analyst"]), UserContext(roles=["analyst"]).model_dump())],
                         ids=["no_user_context", "a_given_user_context"])
def test_the_sdk_runs_a_question_with_no_user_context_or_passes_a_given_one_through(monkeypatch, given, expected):
    engine, graph = _engine(monkeypatch)

    result = engine.run_query("How many customers are there?", **({} if given is None else {"user_context": given}))

    assert isinstance(result, QueryResult)
    [state] = graph.states
    assert state["user_context"] == expected

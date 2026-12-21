"""Per-node models and optional temperature through a real run.

``FakeLLMServer(reject_temperature=True)`` answers any request carrying a
temperature with the HTTP 400 gpt-5.5 returned on 2026-09-20, so the error a
user sees is checked end to end without a key or a real model.
"""
from __future__ import annotations

import json
import re

import pytest

from nl2sql.testing.fake_llm import FakeLLMServer

from .conftest import _base_env, private_storage, project_config, run_cli, run_in_process
from .recordings_chinook import RULES_COUNT_CUSTOMERS

FAKE_KEY = "-".join(["fake", "key", "for", "e2e"])
QUESTION = "How many customers are there?"
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _write_config(demo_project, name, server, default, agents=None, store=None):
    """``<demo>/<name>``: the llm section on ``server``; with ``store``, a private store tracing every run."""
    llm = {"provider": "openai", "base_url": server.base_url, "api_key": "${env:OPENAI_API_KEY}", **default,
           "agents": agents or {}}
    project_config(demo_project, name, llm=llm,
                   settings={"traces": {"mode": "always"}} if store is not None else None,
                   storage=private_storage(demo_project, store) if store is not None else None)


def _env():
    env = _base_env()
    env["OPENAI_API_KEY"] = FAKE_KEY
    return env


@pytest.mark.e2e
def test_a_rejected_temperature_tells_the_user_what_to_set(demo_project, tmp_path):
    server = FakeLLMServer(RULES_COUNT_CUSTOMERS, reject_temperature=True).start()
    try:
        _write_config(demo_project, "temp-rejected.yaml", server,
                      {"model": "gpt-5.5", "temperature": 0.0}, store=tmp_path)
        r = run_cli(demo_project, _env(), "run", QUESTION, config="temp-rejected.yaml")
    finally:
        server.stop()

    out = ANSI.sub("", r.stdout + r.stderr)
    flat = re.sub(r"\s+", " ", out)  # Rich wraps long messages
    assert "Model 'gpt-5.5'" in flat, out
    assert "temperature: null" in flat, out
    assert "Traceback" not in out
    # The resolver's answerability check is the first LLM call; it failed, so
    # nothing else was asked.
    assert [c["name"] for c in server.calls] == ["AnswerabilityResponse"]


@pytest.mark.e2e
def test_per_node_models_and_temperatures_reach_the_wire_and_the_trace(demo_project, tmp_path, monkeypatch):
    server = FakeLLMServer(RULES_COUNT_CUSTOMERS).start()
    try:
        _write_config(demo_project, "per-node.yaml", server, {"model": "gpt-5.4"},
                      agents={"ast_planner": {"model": "gpt-5.5", "temperature": None}}, store=tmp_path)
        r = run_in_process(monkeypatch, demo_project, QUESTION, config="per-node.yaml", key=FAKE_KEY)
    finally:
        server.stop()
    assert r.status != "error", r.errors

    sent = {c["name"]: c["body"] for c in server.calls}
    assert sent["DecomposerResponse"]["model"] == "gpt-5.4"
    assert sent["DecomposerResponse"]["temperature"] == 0.0
    assert sent["PlannerAnswer"]["model"] == "gpt-5.5"
    assert "temperature" not in sent["PlannerAnswer"]
    assert sent["AggregatedResponse"]["model"] == "gpt-5.4"
    assert all(body["seed"] == 42 for body in sent.values())

    [path] = list((tmp_path / "traces").glob("*.json"))
    doc = json.loads(path.read_text(encoding="utf-8"))
    assert doc["llm"]["by_node"] == {"datasource_resolver": "gpt-5.4", "decomposer": "gpt-5.4",
                                     "ast_planner": "gpt-5.5", "answer_synthesizer": "gpt-5.4"}
    assert doc["llm"]["configured"]["astplanner"] == {"provider": "openai", "model": "gpt-5.5",
                                                      "temperature": None}
    params = {call["key"]["node"]: call["params"]
              for node in doc["nodes"] for call in node["llm_calls"]}
    assert "temperature" not in params["ast_planner"]
    assert params["decomposer"]["temperature"] == 0.0
    usage_models = {c["node"]: c["model"] for c in doc["result"]["usage"]["calls"]}
    assert usage_models == {"datasource_resolver": "gpt-5.4", "decomposer": "gpt-5.4",
                            "ast_planner": "gpt-5.5", "answer_synthesizer": "gpt-5.4"}

    # Replay rebuilds each agent's client the same way and serves the recording.
    replay = run_cli(demo_project, _env(), "trace", "replay", str(path), config="per-node.yaml")
    replay_out = ANSI.sub("", replay.stdout)
    assert replay.returncode == 0, replay_out + replay.stderr
    assert "matches the recording" in replay_out

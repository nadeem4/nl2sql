"""``scripts/record_demo_answers.py`` against a stand-in Claude: what it records replays in Chat with no key.

The stand-in answers two starter questions and fails the rest, and reports token usage, so the spend cap has
something to add up. Nothing here uses a real key.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from nl2sql import LLM, NL2SQL, UserContext, load_config
from nl2sql.llm.replay import Recording, ReplayChatModel, ReplayProvider, ReplayStore, extract_question
from nl2sql.registry import Registry

SCRIPT = Path(__file__).resolve().parents[4] / "scripts" / "record_demo_answers.py"
FAKE_KEY = "-".join(["sk", "ant", "api03", "recordrun" + "g" * 24 + "4d2e"])
ARTIST = "Which artist has the most albums?"
CUSTOMERS = "How many customers do we have, by country?"
TRACKS = "What is the longest track in each genre?"
ASKED = []

def _answers(question):
    return [
        Recording("VerifiedQueryChoice", question, {"query_id": "none_of_these", "reason": "none fits"}),
        Recording("AnswerabilityResponse", question, {"answerable_datasource_ids": ["chinook"], "reason": "music"}),
        Recording("DecomposerResponse", question, {
            "sub_queries": [{"id": "sq_1", "datasource_id": "chinook", "intent": "albums per artist",
                             "metrics": [{"name": "album_count", "aggregation": "count"}], "filters": [],
                             "group_by": [], "expected_schema": [{"name": "album_count", "dtype": "int"}]}],
            "combine_groups": [{"group_id": "g1", "operation": "standalone", "inputs": [{"subquery_id": "sq_1"}],
                                "join_keys": []}],
            "post_combine_ops": [], "unmapped_subqueries": []}),
        Recording("PlannerAnswer", "albums per artist", {"plan": {
            "reasoning": "Count the albums.", "tables": [{"name": "Album", "alias": "t1"}], "joins": [],
            "select_items": [{"alias": "album_count", "expr": {
                "kind": "func", "func_name": "COUNT", "is_aggregate": True,
                "args": [{"kind": "column", "alias": "t1", "column_name": "AlbumId"}]}}]}}),
        Recording("AggregatedResponse", question, {"summary": "There are 347 albums.", "format_type": "text",
                                                 "content": "There are 347 albums."}),
    ]


_PIPELINE = [*_answers(ARTIST), *_answers(TRACKS)]


class _Claude(ReplayChatModel):
    def _generate(self, messages, stop=None, run_manager=None, schema_name=None, **kwargs):
        ASKED.append(extract_question(messages[-1].content))
        if schema_name == "ModelStep":
            asked = extract_question(messages[-1].content)
            text = json.loads(asked[: asked.rindex(" (turn ")])
            step = ({"call": {"name": "ask", "args": {"question": text}}} if asked.endswith("step 1)")
                    else {"reply": "There are 347 albums."})
            self.store.add(Recording("ModelStep", asked, step))
        try:
            result = super()._generate(messages, schema_name=schema_name, **kwargs)
        except Exception as exc:
            raise RuntimeError(f"401 for key {FAKE_KEY}") from exc
        message = result.generations[0].message
        message.response_metadata = {"model_name": "claude-opus-5", "model_provider": "anthropic"}
        message.usage_metadata = {"input_tokens": 10_000, "output_tokens": 0, "total_tokens": 10_000}
        return result


class _Anthropic(ReplayProvider):
    def create(self, agent):
        return _Claude(store=ReplayStore(_PIPELINE), model=agent.model)


@pytest.fixture
def script(monkeypatch):
    spec = importlib.util.spec_from_file_location("record_demo_answers", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    default = Registry.default

    def registry():
        found = default()
        found.add_llm("anthropic", _Anthropic(), replace=True)
        return found

    monkeypatch.setattr(Registry, "default", registry)
    monkeypatch.setattr("nl2sql.datasets.demo.DEMO_QUESTIONS", [CUSTOMERS, ARTIST])
    monkeypatch.setattr(module, "FOLLOW_UPS", [])
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    ASKED.clear()
    return module


def test_a_recorded_chat_turn_replays_for_the_viewer_and_the_admin_with_no_key(script, demo_project, tmp_path,
                                                                             capsys, caplog):
    out = tmp_path / "out.json"

    status = script.main(["--out", str(out), "--dir", str(tmp_path / "demo")])

    printed = capsys.readouterr()
    assert status == 1  # the customers question has no stand-in answer
    assert "Spent $" in printed.out
    assert FAKE_KEY not in printed.out + printed.err + caplog.text + out.read_text(encoding="utf-8")

    registry = Registry.default()
    registry.add_llm("recorded", ReplayProvider(ReplayStore.load(out)))
    config = load_config(tmp_path / "demo" / "nl2sql.yaml").model_copy(
        update={"llm": LLM(provider="recorded", model="recorded")})
    with NL2SQL(config, registry=registry) as engine:
        for role in ("viewer", "admin"):
            user = UserContext(user_id=role, roles=[role])
            conversation = engine.conversations.start(user_context=user, datasource_id="chinook")
            turn = engine.conversations.ask(conversation.id, ARTIST, user_context=user)
            assert (turn.status, [s.status for s in turn.steps]) == ("answered", ["ok"]), role


def test_the_spend_cap_stops_the_run_and_keeps_the_answers_it_did_not_reach(script, demo_project, tmp_path,
                                                                           capsys):
    out = tmp_path / "out.json"
    ReplayStore([Recording("DecomposerResponse", CUSTOMERS, {"old": True})]).save(out)

    status = script.main(["--out", str(out), "--dir", str(tmp_path / "demo"), "--max-usd", "0.8"])

    printed = capsys.readouterr()
    assert status == 1
    assert "Stopped at the spend cap" in printed.out
    assert ReplayStore.load(out).covered([CUSTOMERS, ARTIST]) == [CUSTOMERS, ARTIST]


def test_an_interrupted_run_keeps_what_it_finished_and_resume_records_only_the_rest(script, demo_project, tmp_path,
                                                                                   monkeypatch):
    monkeypatch.setattr("nl2sql.datasets.demo.DEMO_QUESTIONS", [CUSTOMERS, ARTIST, TRACKS])
    out, args = tmp_path / "out.json", ["--out", str(tmp_path / "out.json"), "--dir", str(tmp_path / "demo")]
    ReplayStore([Recording("DecomposerResponse", CUSTOMERS, {"old": True})]).save(out)
    play, played = script.record_conversations, []

    def interrupted(engine, recorder, scripts, **kwargs):
        if len(played) == 2:
            raise KeyboardInterrupt
        played.append(scripts)
        return play(engine, recorder, scripts, **kwargs)

    monkeypatch.setattr(script, "record_conversations", interrupted)
    with pytest.raises(KeyboardInterrupt):
        script.main(args)

    store = ReplayStore.load(out)
    assert store.stepped([ARTIST, TRACKS, CUSTOMERS]) == [ARTIST, TRACKS]
    assert store.covered([CUSTOMERS]) == [CUSTOMERS]

    monkeypatch.setattr(script, "record_conversations", play)
    ASKED.clear()
    script.main([*args, "--resume"])

    assert ASKED and not [q for q in ASKED if ARTIST in q or TRACKS in q]
    store = ReplayStore.load(out)
    assert store.stepped([ARTIST, TRACKS]) == [ARTIST, TRACKS]
    assert store.covered([CUSTOMERS, ARTIST, TRACKS]) == [ARTIST, TRACKS]


@pytest.mark.parametrize("target", [(_Anthropic, "create"), (NL2SQL, "__init__"), (NL2SQL, "check")], ids=["upstream", "engine start-up", "check"])
def test_a_failure_before_the_first_question_does_not_print_the_key(script, demo_project, tmp_path, monkeypatch,
                                                                    capsys, caplog, target):
    def fail(*args, **kwargs):
        raise RuntimeError(f"401 for key {FAKE_KEY}")

    monkeypatch.setattr(*target, fail)

    status = script.main(["--out", str(tmp_path / "out.json"), "--dir", str(tmp_path / "demo")])

    printed = capsys.readouterr()
    assert status == 1
    assert "RuntimeError" in printed.err
    assert FAKE_KEY not in printed.out + printed.err + caplog.text

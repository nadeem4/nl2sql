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
FEWEST = "And which has the fewest?"
ASKED = []
PLANS = []  # when set, the planner's next answers, in order

def _plan(column="AlbumId", table="Album"):
    return {"plan": {
        "reasoning": "Count the rows.", "tables": [{"name": table, "alias": "t1"}], "joins": [],
        "select_items": [{"alias": "album_count", "expr": {
            "kind": "func", "func_name": "COUNT", "is_aggregate": True,
            "args": [{"kind": "column", "alias": "t1", "column_name": column}]}}]}}


def _answers(question, intent):
    return [
        Recording("VerifiedQueryChoice", question, {"query_id": "none_of_these", "reason": "none fits"}),
        Recording("AnswerabilityResponse", question, {"answerable_datasource_ids": ["chinook"], "reason": "music"}),
        Recording("DecomposerResponse", question, {
            "sub_queries": [{"id": "sq_1", "datasource_id": "chinook", "intent": intent,
                             "metrics": [{"name": "album_count", "aggregation": "count"}], "filters": [],
                             "group_by": [], "expected_schema": [{"name": "album_count", "dtype": "int"}]}],
            "combine_groups": [{"group_id": "g1", "operation": "standalone", "inputs": [{"subquery_id": "sq_1"}],
                                "join_keys": []}],
            "post_combine_ops": [], "unmapped_subqueries": []}),
        Recording("PlannerAnswer", intent, _plan()),
        Recording("AggregatedResponse", question, {"summary": "There are 347 albums.", "format_type": "text",
                                                   "content": "There are 347 albums."}),
    ]


# The first two intents differ only in what the plan cache ignores.
_PIPELINE = [*_answers(ARTIST, "albums per artist"), *_answers(TRACKS, "Albums per artist."),
             *_answers(FEWEST, "fewest albums")]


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
        if schema_name == "PlannerAnswer" and PLANS:
            message.tool_calls[0]["args"] = PLANS.pop(0)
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
    PLANS.clear()
    return module


def _visitor(tmp_path, out):
    """A keyless engine over the recorded file, with the project's own settings (the plan cache on)."""
    registry = Registry.default()
    registry.add_llm("recorded", ReplayProvider(ReplayStore.load(out)))
    config = load_config(tmp_path / "demo" / "nl2sql.yaml").model_copy(
        update={"llm": LLM(provider="recorded", model="recorded")})
    return NL2SQL(config, registry=registry)


def test_a_recorded_chat_turn_replays_for_the_viewer_and_the_admin_with_no_key(script, demo_project, tmp_path,
                                                                             capsys, caplog):
    out = tmp_path / "out.json"

    status = script.main(["--out", str(out), "--dir", str(tmp_path / "demo")])

    printed = capsys.readouterr()
    assert status == 1  # the customers question has no stand-in answer
    assert "Spent $" in printed.out
    line = next(line for line in printed.out.splitlines() if f"not recorded: {CUSTOMERS}" in line)
    assert "live turn: error" in line
    assert FAKE_KEY not in printed.out + printed.err + caplog.text + out.read_text(encoding="utf-8")

    with _visitor(tmp_path, out) as engine:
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
    assert store.opening([ARTIST, TRACKS, CUSTOMERS]) == [ARTIST, TRACKS]
    assert store.covered([CUSTOMERS]) == [CUSTOMERS]

    monkeypatch.setattr(script, "record_conversations", play)
    ASKED.clear()
    script.main([*args, "--resume"])

    assert ASKED and not [q for q in ASKED if ARTIST in q or TRACKS in q]
    store = ReplayStore.load(out)
    assert store.opening([ARTIST, TRACKS]) == [ARTIST, TRACKS]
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


def test_near_identical_questions_and_a_follow_up_all_replay(script, demo_project, tmp_path, monkeypatch):
    monkeypatch.setattr("nl2sql.datasets.demo.DEMO_QUESTIONS", [ARTIST, TRACKS])
    monkeypatch.setattr(script, "FOLLOW_UPS", [(ARTIST, FEWEST)])
    out = tmp_path / "out.json"

    assert script.main(["--out", str(out), "--dir", str(tmp_path / "demo")]) == 0

    with _visitor(tmp_path, out) as engine:
        user = UserContext(user_id="visitor", roles=["viewer"])
        for messages in ([TRACKS], [ARTIST, FEWEST]):  # the near-twin first, its plan cache cold
            conversation = engine.conversations.start(user_context=user)
            for message in messages:
                turn = engine.conversations.ask(conversation.id, message, user_context=user)
                assert (turn.status, [s.status for s in turn.steps]) == ("answered", ["ok"]), message


def test_a_question_whose_replay_returns_other_rows_is_not_recorded(script, demo_project, tmp_path, monkeypatch,
                                                                   capsys):
    monkeypatch.setattr("nl2sql.datasets.demo.DEMO_QUESTIONS", [ARTIST, TRACKS])
    monkeypatch.setattr(f"{__name__}._PIPELINE", [*_answers(ARTIST, "same"), *_answers(TRACKS, "same")])
    PLANS.extend([_plan(), _plan("TrackId", "Track")])  # one key, two plans: the second replaces the first
    out = tmp_path / "out.json"

    status = script.main(["--out", str(out), "--dir", str(tmp_path / "demo")])

    assert status == 1
    assert f"not recorded: {ARTIST} (replay: other rows)" in capsys.readouterr().out
    assert ReplayStore.load(out).opening([ARTIST, TRACKS]) == [TRACKS]


def test_a_question_that_replays_only_outside_its_own_datasource_is_not_recorded(script, demo_project, tmp_path,
                                                                                 monkeypatch, capsys):
    """Chat asks a starter with its datasource picked; the stand-in answers this support starter from chinook."""
    monkeypatch.setattr("nl2sql.datasets.demo.DEMO_QUESTIONS", [ARTIST])
    monkeypatch.setattr("nl2sql.datasets.demo.DEMO_QUESTIONS_BY_DATASOURCE",
                        {"chinook": [], "support": [ARTIST], "webanalytics": []})
    out = tmp_path / "out.json"

    status = script.main(["--out", str(out), "--dir", str(tmp_path / "demo")])

    assert status == 1
    assert f"not recorded: {ARTIST} (replay: " in capsys.readouterr().out
    assert ReplayStore.load(out).opening([ARTIST]) == []

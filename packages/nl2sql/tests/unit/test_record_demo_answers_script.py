"""The decisions in ``scripts/record_demo_answers.py`` that need no model.

The recording itself, through a stand-in Anthropic upstream, is the e2e test
``tests/e2e/test_record_demo_answers_fake_llm.py``. Nothing here uses a real key.
"""
import importlib.util
import logging
from pathlib import Path
from types import SimpleNamespace

SCRIPT = Path(__file__).resolve().parents[4] / "scripts" / "record_demo_answers.py"
FAKE_CLAUDE = "-".join(["sk", "ant", "api03", "recordscript" + "e" * 24 + "7f1a"])
FAKE_OPENAI = "-".join(["sk", "proj", "recordscript" + "f" * 24 + "2b9c"])


def _load():
    spec = importlib.util.spec_from_file_location("record_demo_answers", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _clear(monkeypatch):
    for name in ("OPENAI_API_KEY", "OPENROUTER_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)


def test_the_key_is_read_from_the_env_file_without_writing_the_environment(tmp_path, monkeypatch):
    import os

    _clear(monkeypatch)
    env = tmp_path / ".env"
    env.write_text(f"ANTHROPIC_API_KEY={FAKE_CLAUDE}\nOPENAI_API_KEY={FAKE_OPENAI}\n", encoding="utf-8")
    before = dict(os.environ)

    assert _load().recording_key(env) == FAKE_CLAUDE
    assert dict(os.environ) == before


def test_a_key_already_exported_wins_over_the_file(tmp_path, monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_CLAUDE)
    env = tmp_path / ".env"
    env.write_text("ANTHROPIC_API_KEY=something-else-entirely\n", encoding="utf-8")

    assert _load().recording_key(env) == FAKE_CLAUDE


def test_no_key_records_nothing_and_says_so_without_running(tmp_path, monkeypatch, capsys):
    _clear(monkeypatch)
    out = tmp_path / "out.json"

    status = _load().main(["--env-file", str(tmp_path / "missing.env"), "--out", str(out)])

    assert status == 2
    assert not out.exists()
    assert "No ANTHROPIC_API_KEY" in capsys.readouterr().err


def test_without_the_anthropic_extra_it_says_what_to_install_without_running(tmp_path, monkeypatch, capsys):
    """It used to die deep in a traceback that asked to report a bug."""
    import sys

    _clear(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_CLAUDE)
    monkeypatch.setitem(sys.modules, "langchain_anthropic", None)  # find_spec reports it missing
    out = tmp_path / "out.json"

    status = _load().main(["--env-file", str(tmp_path / "missing.env"), "--out", str(out)])

    assert status == 2
    assert not out.exists()
    assert 'pip install "nl2sql-engine[anthropic]"' in capsys.readouterr().err


class _Result:
    def __init__(self, ok, rows=1):
        self.status = "success" if ok else "error"
        self.final_answer = {"summary": "ok"} if ok else None
        self.errors = [] if ok else [{"message": "boom"}]
        self.result_manifest = [SimpleNamespace(node_id="n1", row_count=rows)]


def test_record_script_writes_the_store(tmp_path):
    """The recorder keeps what the upstream answered for the questions whose runs succeeded, and the file replays.

    The upstream is the replay provider over a small store: no key, no network.
    """
    from pydantic import BaseModel

    from nl2sql.llm.providers import ResolvedAgent
    from nl2sql.llm.replay import Recorder, Recording, ReplayProvider, ReplayStore
    from nl2sql.llm.wires import structured

    class Thing(BaseModel):
        count: int

    good, bad, empty = "How many customers are there?", "Which genre sold the most?", "Who bought nothing?"
    upstream = ReplayProvider(ReplayStore([Recording("Thing", good, {"count": 59}),
                                           Recording("Thing", bad, {"count": 1}),
                                           Recording("Thing", empty, {"count": 0})]))
    recorder = Recorder(upstream, provider="anthropic")
    client = recorder.create(ResolvedAgent(name="default", model="claude-opus-5", temperature=None))

    class Engine:
        def run_query(self, question, user_context=None):
            structured(client, Thing).invoke(f"[USER_QUERY]\n{question}\n")
            return _Result(question != bad, rows=0 if question == empty else 1)

    recorded = _load().record_answers(Engine(), recorder, [good, bad, empty])
    out = tmp_path / "out.json"
    recorder.store.save(out)

    assert recorded == [good]
    saved = ReplayStore.load(out)
    assert [(r.name, r.when) for r in saved._recordings] == [("Thing", good)]
    assert (saved.provider, saved.model) == ("anthropic", "claude-opus-5")


def test_record_script_keeps_only_the_turns_answered_with_rows_and_what_was_already_recorded():
    """A turn that fails, asks back or returns no rows leaves the store as it was, finished questions included."""
    from nl2sql.llm.replay import Recorder, Recording, ReplayProvider, ReplayStore

    good, failed, clarify, empty = "Who spends most?", "And the rest?", "Which customers are best?", "Who is idle?"
    recorder = Recorder(ReplayProvider(ReplayStore()), provider="anthropic")
    finished = Recording("DecomposerResponse", "Which albums?", {"v": "finished"})
    recorder.store.add(finished)
    statuses = {good: "answered", failed: "error", clarify: "needs_clarification", empty: "answered"}

    class Conversations:
        def start(self, user_context=None):
            return SimpleNamespace(id="c1")

        def ask(self, conversation_id, text, user_context=None):
            recorder.store.add(Recording("ModelStep", f'"{text}" (turn 1, step 1)', {"reply": "x"}))
            if text != good:
                recorder.store.add(Recording("DecomposerResponse", "Which albums?", {"v": "overwritten"}))
            step = SimpleNamespace(call=SimpleNamespace(name="ask"), status="ok", trace_id=text,
                                   error=None, result=SimpleNamespace(
                                       result_manifest=[SimpleNamespace(node_id="n1")],
                                       errors=[{"error_code": "PLANNER_FAILED", "message": "secret"}]
                                       if text == failed else []))
            return SimpleNamespace(status=statuses[text], steps=[step], error=None)

    class Results:
        def page(self, run_id, result_id, limit=None, user_context=None):
            return SimpleNamespace(rows=[] if run_id == empty else [[1]])

    engine = SimpleNamespace(conversations=Conversations(), results=Results())

    reasons = {}

    kept = _load().record_conversations(engine, recorder, [[good], [failed], [clarify], [empty]], reasons=reasons)

    assert list(kept) == [good]
    assert reasons == {failed: "live turn: error PLANNER_FAILED", clarify: "live turn: needs_clarification",
                       empty: "live turn: answered, no rows"}
    assert recorder.store.opening(statuses) == [good]
    assert recorder.store.find("DecomposerResponse", "User Query: Which albums?").payload == {"v": "finished"}


def test_a_log_call_that_cannot_be_formatted_does_not_raise_or_show_its_arguments(caplog):
    with _load().masked_logs(FAKE_CLAUDE):
        logging.getLogger("nl2sql.test").warning("%d rows", FAKE_CLAUDE)

    assert "could not be formatted" in caplog.text
    assert FAKE_CLAUDE not in caplog.text

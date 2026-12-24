"""Records real answers to the demo's guided questions, for the hosted demo's keyless path.

A visitor to the hosted demo who has not pasted a key is answered from these
recordings. This builds a fresh demo project (a temporary one unless ``--dir``
names one), asks every guided question with Claude as a Chat turn, and writes
``packages/nl2sql/src/nl2sql/datasets/recordings/chinook.json``. From the
repository root::

    python scripts/record_demo_answers.py [--resume]

It spends money, at most ``--max-usd`` (5 by default) a run. The file is saved
after every conversation, so a run that stops early loses only the one in
flight, and ``--resume`` records just what is missing. The key is
``ANTHROPIC_API_KEY`` from the environment or the repository root's ``.env``
and is never printed. See "Making the recordings" in
``docs/deployment/hosted-demo.md``.

Exit status: 0 when every message was recorded, 1 when some were not,
the cap stopped the run or it failed, 2 when there is no key or
``langchain-anthropic`` is not installed.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import logging
import pathlib
import shutil
import sys
import tempfile
from typing import Dict, Iterator, List, Optional

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "packages" / "nl2sql" / "src" / "nl2sql" / "datasets" / "recordings" / "chinook.json"
QUESTION_RESERVE_USD = 0.5
CALL_RESERVE_USD = 0.25


def _parse(argv: Optional[List[str]]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--dir", type=pathlib.Path, default=None,
                        help="demo project to record in (default: a fresh temporary one)")
    parser.add_argument("--out", type=pathlib.Path, default=OUT, help="where the recordings are written")
    parser.add_argument("--env-file", type=pathlib.Path, default=ROOT / ".env",
                        help="dotenv file to read the key from when it is not in the environment")
    parser.add_argument("--resume", action="store_true",
                        help="keep the conversations --out already replays and record the rest")
    parser.add_argument("--max-usd", type=float, default=5.0, help="the most the run may spend (default: 5)")
    return parser.parse_args(argv)


def recording_key(env_file: pathlib.Path) -> Optional[str]:
    """The Claude key: the exported ``ANTHROPIC_API_KEY``, else the one in ``env_file``.

    The file is read, not loaded: nothing is written to the environment.
    """
    from dotenv import dotenv_values

    from nl2sql.llm.providers import api_key_from_env, env_var_for_provider

    key = (api_key_from_env("anthropic") or "").strip()
    if not key and env_file.is_file():
        key = (dotenv_values(env_file).get(env_var_for_provider("anthropic")) or "").strip()
    return key or None


@contextlib.contextmanager
def masked_logs(key: str) -> Iterator[None]:
    """Keeps ``key`` out of every log line: the engine logs a provider's error text as it came."""
    factory = logging.getLogRecordFactory()

    def make(*args, **kwargs):
        record = factory(*args, **kwargs)
        try:
            message = record.getMessage().replace(key, "[key]")
        except Exception:  # its arguments may hold the key, so none of the call is kept
            message = "a log message could not be formatted"
        record.msg, record.args, record.exc_info = message, (), None
        return record

    logging.setLogRecordFactory(make)
    try:
        yield
    finally:
        logging.setLogRecordFactory(factory)


def record_answers(engine, recorder, questions: List[str], *, user_context=None) -> List[str]:
    """Asks ``questions`` through ``engine``, whose models are ``recorder``'s; returns those that were recorded.

    A question counts as recorded only when its run succeeded -- rows, an answer,
    no error. A failed run leaves the store as it was (a run that died in the
    aggregator still made its decomposer and planner calls), so the store never
    answers a question the live engine could not.
    """
    recorded = []
    for question in questions:
        before = recorder.store.snapshot()
        try:
            result = engine.run_query(question, user_context=user_context)
            ok = (result.status == "success" and bool(result.final_answer) and not result.errors
                  and any(saved.row_count for saved in result.result_manifest))
        except Exception as exc:  # one question failing must not lose the others
            print(f"  failed: {question} ({type(exc).__name__})", file=sys.stderr)
            ok = False
        if ok:
            recorded.append(question)
        else:
            recorder.store.restore(before)
    return recorded


def save_recordings(new, old, drop, out: pathlib.Path) -> None:
    """Writes ``new`` and what it does not replace of ``old``, whose recordings for ``drop`` go."""
    from nl2sql.llm.replay import ReplayStore

    for message in drop:
        old.discard(message)
    merged = ReplayStore()
    merged.fill(new)
    merged.fill(old)
    partial = out.with_name(out.name + ".partial")
    merged.save(partial)  # then swapped in, so an interrupt never leaves half a file
    partial.replace(out)


# The conversations recorded for Chat: each guided question, some with a follow-up that leans on it.
FOLLOW_UPS = [
    ("Who are the top 5 customers by total spend?", "And the top 10?"),
    ("Which genre sells the most tracks?", "And the top 3?"),
    ("Which artist has the most albums?", "And the top 5?"),
]


def chat_scripts(questions: List[str]) -> List[List[str]]:
    """Each script is the messages of one conversation, in order; a follow-up shares its question's."""
    follow_ups = dict(FOLLOW_UPS)
    return [[q, follow_ups[q]] if q in follow_ups else [q] for q in questions]


def _outcome(engine, turn, user_context) -> Optional[list]:
    """The status and rows of each step of a turn answered with rows from the data, else None."""
    if turn.status != "answered":
        return None
    steps = [(step.status,
              [engine.results.page(step.trace_id, saved.node_id, user_context=user_context).rows
               for saved in step.result.result_manifest] if step.call.name == "ask" and step.status == "ok" else [])
             for step in turn.steps]
    return steps if any(any(rows) for _, rows in steps) else None


def _reason(turn) -> str:
    """Why ``turn`` has no outcome: its status and error codes, never a message, which may quote the key."""
    codes = [error["code"] for error in [turn.error, *(step.error for step in turn.steps)] if error]
    codes += [error["error_code"] for step in turn.steps if step.result for error in step.result.errors]
    if turn.status == "answered" and not codes:
        return "answered, no rows"
    return " ".join([turn.status, *dict.fromkeys(codes)])


def record_conversations(engine, recorder, scripts: List[List[str]], *, user_context=None,
                         reasons: Optional[Dict[str, str]] = None) -> Dict[str, list]:
    """Plays each script as a conversation; returns the outcome of each message answered with rows.

    Any other turn leaves the store as it was, and ends that conversation: its later messages would lean on a
    turn that is gone. ``reasons`` gets why, by message.
    """
    kept, reasons = {}, {} if reasons is None else reasons
    for script in scripts:
        conversation = engine.conversations.start(user_context=user_context)
        for message in script:
            before = recorder.store.snapshot()
            try:
                turn = engine.conversations.ask(conversation.id, message, user_context=user_context)
                outcome = _outcome(engine, turn, user_context)
                if outcome is None:
                    reasons[message] = f"live turn: {_reason(turn)}"
            except Exception as exc:  # one conversation failing must not lose the others
                print(f"  failed: {message} ({type(exc).__name__})", file=sys.stderr)
                reasons[message] = f"live turn: {type(exc).__name__}"
                outcome = None
            if outcome is None:
                recorder.store.restore(before)
                break
            kept[message] = outcome
    return kept


def replay(engine, shelf, store, script: List[str], user_context, datasource_id: str,
           reasons: Optional[Dict[str, str]] = None) -> Dict[str, list]:
    """The outcomes of ``script`` asked of ``engine``, whose model replays ``shelf``, holding ``store``.

    A message has one only when it gives the same rows with ``datasource_id`` picked, as Chat asks a starter,
    and with none, as a REST caller may.
    """
    shelf.restore(store.snapshot())
    free, picked = (_play(engine, script, user_context, pick, reasons) for pick in (None, datasource_id))
    return {message: outcome for message, outcome in free.items() if picked.get(message) == outcome}


def _play(engine, script: List[str], user_context, datasource_id: Optional[str],
          reasons: Optional[Dict[str, str]]) -> Dict[str, list]:
    conversation = engine.conversations.start(user_context=user_context, datasource_id=datasource_id)
    outcomes = {}
    for message in script:
        turn = engine.conversations.ask(conversation.id, message, user_context=user_context)
        outcome = _outcome(engine, turn, user_context)
        if outcome is None:
            if reasons is not None:
                reasons.setdefault(message, f"replay: {_reason(turn)}")
            break
        outcomes[message] = outcome
    return outcomes


def main(argv: Optional[List[str]] = None) -> int:
    args = _parse(argv)
    key = recording_key(args.env_file)
    if not key:
        print("No ANTHROPIC_API_KEY in the environment or in "
              f"{args.env_file}. Nothing was recorded.", file=sys.stderr)
        return 2

    if importlib.util.find_spec("langchain_anthropic") is None:
        from nl2sql.llm.wires.anthropic import EXTRA_HINT

        print(f"Recording uses Claude, which needs langchain-anthropic. {EXTRA_HINT}. "
              "Nothing was recorded.", file=sys.stderr)
        return 2

    from nl2sql import LLM, NL2SQL, UserContext, load_config, prepare_demo
    from nl2sql.datasets.demo import DEMO_POLICIES, DEMO_QUESTIONS, DEMO_QUESTIONS_BY_DATASOURCE
    from nl2sql.limits import Budget
    from nl2sql.llm.providers import DEFAULT_MODELS, default_temperature_for
    from nl2sql.llm.replay import Recorder, ReplayProvider, ReplayStore
    from nl2sql.registry import Registry

    scratch = budget = None
    directory = args.dir
    if directory is None:
        scratch = tempfile.mkdtemp(prefix="nl2sql-record-")
        directory = pathlib.Path(scratch) / "demo"
    try:
        # The demo project is written with no key (the replay provider); only the engine records, with Claude.
        config_path = prepare_demo(directory, provider="replay")
        registry = Registry.default()
        budget = Budget(max_cost_usd=args.max_usd - CALL_RESERVE_USD, setting="--max-usd")
        recorder = Recorder(registry.load("llm", "anthropic"), provider="anthropic", callbacks=budget.callbacks())
        registry.add_llm("record", recorder)
        loaded = load_config(config_path)
        # A cached plan answers without a model call, which would leave that question's plan unrecorded.
        settings = loaded.settings.model_copy(update={
            "pipeline": loaded.settings.pipeline.model_copy(update={"plan_cache": False})})
        config = loaded.model_copy(update={"settings": settings, "llm": LLM(
            provider="record", model=DEFAULT_MODELS["anthropic"], api_key=key,
            temperature=default_temperature_for("anthropic"))})
        shelf = ReplayStore()
        registry.add_llm("replayed", ReplayProvider(shelf))
        keyless = config.model_copy(update={"llm": LLM(provider="replayed", model="replayed")})
        with masked_logs(key), NL2SQL(config, registry=registry) as engine, \
                NL2SQL(keyless, registry=registry) as visitor:
            engine.check()
            old = ReplayStore.load(args.out) if args.out.is_file() else ReplayStore()
            viewer = DEMO_POLICIES["viewer"]["sample_questions"]

            home = {q: source for source, questions in DEMO_QUESTIONS_BY_DATASOURCE.items() for q in questions}

            def caller(script):
                return UserContext(user_id="recorder", roles=["viewer" if script[0] in viewer else "admin"])

            attempted, played, reasons, chatted, skipped, stopped = [], {}, {}, 0, 0, False
            # The viewer's questions first: the hosted demo depends on them if the cap stops the run.
            scripts = sorted(chat_scripts(list(DEMO_QUESTIONS)), key=lambda s: s[0] not in viewer)
            for script in scripts:
                if (args.resume and old.covered(script[:1])
                        and list(replay(visitor, shelf, old, script, caller(script), home[script[0]])) == script):
                    skipped += 1
                    continue
                if budget.stop or budget.usage.spent() + QUESTION_RESERVE_USD > args.max_usd:
                    stopped = True
                    break
                question = script[0]
                turns = record_conversations(engine, recorder, [script], user_context=caller(script),
                                             reasons=reasons)
                chatted += len(turns)
                attempted += script
                if question in turns and not recorder.store.covered([question]):
                    record_answers(engine, recorder, [question], user_context=caller(script))
                again = replay(visitor, shelf, recorder.store, list(turns), caller(script), home[question], reasons)
                for message, outcome in turns.items():
                    if again.get(message) == outcome:
                        played[message] = outcome
                    else:
                        reasons.setdefault(message, "replay: other rows")
                        recorder.store.discard(message)
                save_recordings(recorder.store, old, [m for m in turns if m in played], args.out)

            if not stopped:  # a finished run keeps nothing stale: only what --resume skipped is left of the old file
                save_recordings(recorder.store, old if args.resume else ReplayStore(), attempted, args.out)
            # Every conversation again, from the file as written: a later recording can take an earlier one's key.
            saved = ReplayStore.load(args.out) if args.out.is_file() else ReplayStore()
            done, lost = set(), []
            for script in scripts:
                again = replay(visitor, shelf, saved, script, caller(script), home[script[0]], reasons)
                for message in script:
                    if (message in again and again[message] == played.get(message, again[message])
                            and (message != script[0] or saved.covered([message]))):
                        done.add(message)
                    else:
                        lost.append(message)
                        reasons.setdefault(message, "replay: other rows" if message in again
                                           else "an earlier message of its conversation is missing")
                        if message in played:
                            saved.discard(message)
            if args.out.is_file():
                save_recordings(saved, ReplayStore(), [], args.out)
    except Exception as exc:  # a traceback would carry the provider's error text, and with it the key
        print(f"Recording failed: {type(exc).__name__}: {str(exc).replace(key, '[key]')}", file=sys.stderr)
        return 1
    finally:
        if scratch:
            shutil.rmtree(scratch, ignore_errors=True)
        if budget:
            print(f"Spent ${budget.usage.spent():.2f}")

    missing = [message for script in scripts for message in script if message in lost]
    print(f"Recorded {len(done & set(DEMO_QUESTIONS))} of {len(DEMO_QUESTIONS)} guided questions to {args.out} "
          f"({chatted} chat messages this run, {skipped} conversations kept)")
    for message in missing:
        print(f"  not recorded: {message} ({reasons[message]})")
    if stopped:
        print(f"Stopped at the spend cap of ${args.max_usd:.2f}; --resume records the rest.")
    return 1 if missing or stopped else 0

if __name__ == "__main__":
    sys.exit(main())

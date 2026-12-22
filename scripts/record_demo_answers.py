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

Exit status: 0 when every guided question was recorded, 1 when some were not,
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
                        help="keep the conversations --out already holds and record the rest")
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
        record.msg, record.args, record.exc_info = record.getMessage().replace(key, "[key]"), (), None
        return record

    logging.setLogRecordFactory(make)
    try:
        yield
    finally:
        logging.setLogRecordFactory(factory)


def record_answers(engine, recorder, questions: List[str], *, user_context=None) -> List[str]:
    """Asks ``questions`` through ``engine``, whose models are ``recorder``'s; returns those that were recorded.

    A question counts as recorded only when its run succeeded -- rows, an answer,
    no error. A failed run's recordings are dropped (a run that died in the
    aggregator still left its decomposer and planner calls behind), so the
    store never answers a question the live engine could not.
    """
    recorded = []
    for question in questions:
        try:
            result = engine.run_query(question, user_context=user_context)
            ok = result.status == "success" and bool(result.final_answer) and not result.errors
        except Exception as exc:  # one question failing must not lose the others
            print(f"  failed: {question} ({type(exc).__name__})", file=sys.stderr)
            ok = False
        if ok:
            recorded.append(question)
        else:
            recorder.store.discard(question)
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


# The conversations recorded for Chat: each guided Chinook question on its own, the scripted follow-ups
# (a second turn that leans on the first) and one question that is ambiguous on purpose.
FOLLOW_UPS = [
    ("Who are the top 5 customers by total spend?", "And the top 10?"),
    ("Which genre sells the most tracks?", "Show that by year instead."),
    ("Which artist has the most albums?", "And which has the fewest?"),
]
CLARIFICATION_QUESTION = "Which customers are our best?"
KEPT = ("answered", "needs_clarification")


def chat_scripts(questions: List[str]) -> List[List[str]]:
    """Each script is the messages of one conversation, in order; a follow-up shares its question's."""
    follow_ups = dict(FOLLOW_UPS)
    return [*[[q, follow_ups[q]] if q in follow_ups else [q] for q in questions], [CLARIFICATION_QUESTION]]


def record_conversations(engine, recorder, scripts: List[List[str]], *, user_context=None) -> Dict[str, str]:
    """Plays each script as a conversation; returns the status of each message whose turn ended answered or asking
    which reading.

    A message whose turn failed (or stopped) loses its model steps and every pipeline run it asked for, as a
    failed ``run_query`` does, and ends that conversation: its later messages would lean on a turn that is gone.
    """
    kept = {}
    for script in scripts:
        conversation = engine.conversations.start(user_context=user_context)
        for message in script:
            try:
                turn = engine.conversations.ask(conversation.id, message, user_context=user_context)
            except Exception as exc:  # one conversation failing must not lose the others
                print(f"  failed: {message} ({type(exc).__name__})", file=sys.stderr)
                recorder.store.discard(message)
                break
            if turn.status in KEPT:
                kept[message] = turn.status
                continue
            recorder.store.discard(message)
            for step in turn.steps:
                recorder.store.discard(getattr(step, "question", None) or message)
            break
    return kept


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
    from nl2sql.datasets.demo import DEMO_POLICIES, DEMO_QUESTIONS
    from nl2sql.limits import Budget
    from nl2sql.llm.providers import DEFAULT_MODELS, default_temperature_for
    from nl2sql.llm.replay import Recorder, ReplayStore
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
        config = load_config(config_path).model_copy(update={"llm": LLM(
            provider="record", model=DEFAULT_MODELS["anthropic"], api_key=key,
            temperature=default_temperature_for("anthropic"))})
        with masked_logs(key), NL2SQL(config, registry=registry) as engine:
            engine.check()
            old = ReplayStore.load(args.out) if args.out.is_file() else ReplayStore()
            viewer = DEMO_POLICIES["viewer"]["sample_questions"]
            done, attempted, chatted, skipped, stopped = set(), [], 0, 0, False
            # The viewer's questions first: the hosted demo depends on them if the cap stops the run.
            for script in sorted(chat_scripts(list(DEMO_QUESTIONS)), key=lambda s: s[0] not in viewer):
                if args.resume and old.stepped(script) == script:
                    done.update(script)
                    skipped += 1
                    continue
                if budget.stop or budget.usage.spent() + QUESTION_RESERVE_USD > args.max_usd:
                    stopped = True
                    break
                question = script[0]
                role = "viewer" if question in viewer else "admin"
                caller = UserContext(user_id="recorder", roles=[role])
                answers = record_conversations(engine, recorder, [script], user_context=caller)
                chatted += len(answers)
                attempted += script
                if question in DEMO_QUESTIONS:
                    if answers.get(question) != "answered":
                        recorder.store.discard(question)
                    elif not recorder.store.covered([question]):
                        record_answers(engine, recorder, [question], user_context=caller)
                recorded = recorder.store.stepped(script)
                done.update(recorded)
                save_recordings(recorder.store, old, recorded, args.out)

            if not stopped:  # a finished run keeps nothing stale: only what --resume skipped is left of the old file
                save_recordings(recorder.store, old if args.resume else ReplayStore(), attempted, args.out)
    except Exception as exc:  # a traceback would carry the provider's error text, and with it the key
        print(f"Recording failed: {type(exc).__name__}: {str(exc).replace(key, '[key]')}", file=sys.stderr)
        return 1
    finally:
        if scratch:
            shutil.rmtree(scratch, ignore_errors=True)
        if budget:
            print(f"Spent ${budget.usage.spent():.2f}")

    missing = [q for q in DEMO_QUESTIONS if q not in done]
    print(f"Recorded {len(DEMO_QUESTIONS) - len(missing)} of {len(DEMO_QUESTIONS)} guided questions to {args.out} "
          f"({chatted} chat messages this run, {skipped} conversations kept)")
    for question in missing:
        print(f"  not recorded: {question}")
    if stopped:
        print(f"Stopped at the spend cap of ${args.max_usd:.2f}; --resume records the rest.")
    return 1 if missing or stopped else 0

if __name__ == "__main__":
    sys.exit(main())

"""The ``replay`` provider through the real pipeline: no key, no network, the packaged recordings.

No fake server is needed: the replay provider is the model. The index is the demo project's, built locally.
"""
from __future__ import annotations

import pytest

from nl2sql import NL2SQL, UserContext, load_config
from nl2sql.datasets.demo import CHINOOK_QUESTIONS, DEMO_POLICIES, DEMO_QUESTIONS, DEMO_QUESTIONS_BY_DATASOURCE
from nl2sql.llm.replay import Recording, ReplayProvider, packaged_store
from nl2sql.registry import Registry

from .conftest import private_storage, project_config

ADMIN = UserContext(user_id="ana", roles=["admin"])
UNRECORDED = "How many tracks are longer than ten minutes?"


def _engine(demo_project, tmp_path, store=None):
    path = project_config(demo_project, "replay.yaml", llm={"provider": "replay", "model": "recorded"}, curated=True,
                          storage=private_storage(demo_project, tmp_path / "store"))
    registry = Registry.default()
    registry.add_llm("replay", ReplayProvider(store if store is not None else packaged_store()), replace=True)
    return NL2SQL(load_config(path), registry=registry)


@pytest.mark.e2e
def test_replay_answers_a_recorded_question_through_the_pipeline(demo_project, tmp_path):
    with _engine(demo_project, tmp_path) as engine:
        result = engine.run_query(CHINOOK_QUESTIONS[0], user_context=ADMIN)

        assert result.status == "success", result.errors
        assert result.sub_queries[0].sql and result.final_answer
        assert {call.model for call in result.usage.calls} <= {packaged_store().model, None}

        missed = engine.run_query(UNRECORDED, user_context=ADMIN)

    assert missed.status == "error"
    assert [e["error_code"] for e in missed.errors] == ["REPLAY_MISS"]
    assert missed.errors[0]["message"] == "No recorded answer for this question. Add an API key to ask it live."


@pytest.mark.e2e
def test_recorded_follow_up_replays_the_models_steps(demo_project, tmp_path):
    """A conversation turn is two recorded model steps (the ask, then the reply) around the recorded pipeline."""
    store = packaged_store()
    text = '"Show me the first guided question"'
    store.add(Recording("ModelStep", f"{text} (turn 1, step 1)",
                        {"call": {"name": "ask", "args": {"question": CHINOOK_QUESTIONS[0]}}}))
    store.add(Recording("ModelStep", f"{text} (turn 1, step 2)", {"reply": "Here is the answer."}))

    with _engine(demo_project, tmp_path, store) as engine:
        conversation = engine.conversations.start(user_context=ADMIN)
        turn = engine.conversations.ask(conversation.id, "Show me the first guided question", user_context=ADMIN)

    assert turn.status == "answered" and turn.reply == "Here is the answer."
    [step] = turn.steps
    assert step.status == "ok" and step.question == CHINOOK_QUESTIONS[0]
    assert step.result.status == "success"


@pytest.mark.e2e
@pytest.mark.parametrize("picked", [True, False])
def test_a_role_denied_the_data_never_gets_the_reply_recorded_from_it(demo_project, tmp_path, picked):
    """The replies were recorded as a role that may read the data; the rows they quote are not the viewer's to see."""
    viewer = UserContext(user_id="vic", roles=["viewer"])
    denied = []
    with _engine(demo_project, tmp_path) as engine:
        for source, questions in DEMO_QUESTIONS_BY_DATASOURCE.items():
            for question in questions:
                conversation = engine.conversations.start(user_context=viewer, datasource_id=source if picked else None)
                turn = engine.conversations.ask(conversation.id, question, user_context=viewer)
                if turn.status != "answered":
                    denied.append(turn)
                    continue
                [step] = turn.steps
                assert step.status == "ok" and step.result.result_manifest, question

    assert len(denied) == len(DEMO_QUESTIONS) - len(DEMO_POLICIES["viewer"]["sample_questions"])
    assert [(turn.reply, turn.error) for turn in denied] == [(None, None)] * len(denied)
    assert all(turn.status == "error" and turn.steps[-1].error for turn in denied)


def _planning_every_time(path):
    """The project's config with the plan cache off, so a repeated question reaches the planner."""
    config = load_config(path)
    pipeline = config.settings.pipeline.model_copy(update={"plan_cache": False})
    return config.model_copy(update={"settings": config.settings.model_copy(update={"pipeline": pipeline})})


@pytest.mark.e2e
def test_every_recorded_question_replays_after_add_demo_on_a_code_built_engine(tmp_path):
    """Try the demo on an empty project: whatever ``llm.recorded`` lists must run, with no REPLAY_MISS."""
    from nl2sql.config import Embeddings, default_llm, starter_config
    from nl2sql.llm.replay import REPLAY

    registry = Registry.default()
    registry.add_llm("replay", REPLAY, replace=True)
    config = starter_config(llm=default_llm("replay"), path=tmp_path / "store").model_copy(
        update={"knowledge": [], "embeddings": Embeddings(provider="local")})
    with NL2SQL(config, registry=registry) as engine:
        engine.add_demo(user_context=ADMIN)
        listed = engine.llm.recorded(DEMO_QUESTIONS)
        assert listed
        failed = {}
        for question in listed:
            result = engine.run_query(question, user_context=ADMIN)
            if result.status != "success":
                failed[question] = [e.get("error_code") for e in result.errors]

    assert failed == {}


@pytest.mark.e2e
def test_every_recorded_question_replays_and_streams_on_a_project_and_after_a_restart(tmp_path):
    """Try the demo on a project: whatever ``llm.recorded`` lists must run and stream, with no REPLAY_MISS.

    The keyless demo answers whole, so no ``answer.delta`` chunks arrive; each stream ends in ``run.finished`` with
    its rows saved. Then a new engine from the same folder: the queries and glossary came back.
    """
    from nl2sql.config import init_project
    from nl2sql.llm.replay import REPLAY

    init_project(tmp_path, provider="replay")
    registry = Registry.default()
    registry.add_llm("replay", REPLAY, replace=True)
    with NL2SQL(_planning_every_time(tmp_path / "nl2sql.yaml"), registry=registry) as engine:
        engine.add_demo(user_context=ADMIN)
        listed = engine.llm.recorded(DEMO_QUESTIONS)
        assert listed
        failed, stream_failed, no_manifest = {}, {}, []
        for question in listed:
            result = engine.run_query(question, user_context=ADMIN)
            if result.status != "success":
                failed[question] = [e.get("error_code") for e in result.errors]
            events = list(engine.stream_query(question, user_context=ADMIN))
            final = events[-1]
            body = final.data.get("result", final.data)
            if final.name != "run.finished" or body.get("status") != "success" or body.get("replay_miss"):
                stream_failed[question] = final.name
            if "result.manifest" not in [e.name for e in events]:
                no_manifest.append(question)

    assert failed == {}
    assert stream_failed == {}
    assert no_manifest == []

    with NL2SQL(_planning_every_time(tmp_path / "nl2sql.yaml"), registry=registry) as engine:
        assert any(str(k.path).endswith("demo-glossary.yaml") for k in engine._runtime.config.knowledge)
        listed = engine.llm.recorded(DEMO_QUESTIONS)
        assert listed
        failed = {}
        for question in listed:
            result = engine.run_query(question, user_context=ADMIN)
            if result.status != "success":
                failed[question] = [e.get("error_code") for e in result.errors]

    assert failed == {}

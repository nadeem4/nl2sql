"""The starter questions a caller is offered: a role with its own list offers no other."""
from nl2sql.llm.replay import Recording, ReplayProvider, ReplayStore
from nl2sql.registry import Registry
from nl2sql import NL2SQL, UserContext
from nl2sql.config.project import demo_config


def _offered(engine, *roles):
    listed = engine.datasources.list(user_context=UserContext(roles=list(roles)))
    return [q for d in listed for q in d.sample_questions]


def test_the_demo_viewer_is_offered_only_the_starters_it_can_answer(tmp_path):
    with NL2SQL(demo_config(path=tmp_path / "state")) as engine:
        viewer, admin = _offered(engine, "viewer"), _offered(engine, "admin")
        both = _offered(engine, "viewer", "admin")

    assert viewer == ["Which artist has the most albums?", "What is the longest track in each genre?",
                      "Which playlists contain tracks from more than three genres?",
                      "Which pages were viewed the most in 2013?"]
    assert set(viewer) < set(admin)
    assert "How many customers do we have, by country?" in admin
    assert both == admin


def test_a_question_is_listed_as_recorded_only_when_its_chat_turn_can_start(tmp_path):
    chat, query_only = "Which artist has the most albums?", "What is the longest track in each genre?"
    store = ReplayStore([Recording("DecomposerResponse", chat, {}), Recording("DecomposerResponse", query_only, {}),
                         Recording("ModelStep", f'"{chat}" (turn 1, step 1)', {"reply": "x"}),
                         Recording("ModelStep", f'"{query_only}" (turn 2, step 1)', {"reply": "x"})])
    registry = Registry.default()
    registry.add_llm("replay", ReplayProvider(store), replace=True)

    with NL2SQL(demo_config(path=tmp_path / "state"), registry=registry) as engine:
        assert engine.llm.recorded([chat, query_only]) == [chat]

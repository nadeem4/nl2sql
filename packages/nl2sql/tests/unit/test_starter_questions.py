"""The starter questions a caller is offered: a role with its own list offers no other."""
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
                      "Which pages were viewed the most last year?"]
    assert set(viewer) < set(admin)
    assert "How many customers do we have, by country?" in admin
    assert both == admin

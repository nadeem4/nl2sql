"""The demo's verified queries run on its databases, and answer the starters a generated plan gets wrong."""
from nl2sql import NL2SQL
from nl2sql.config.project import demo_config


def test_every_verified_query_of_the_demo_returns_rows(tmp_path):
    with NL2SQL(demo_config(path=tmp_path / "state")) as engine:
        report = engine.curated.test()

    assert report.ok, [e for e in report.entries if e.status != "PASS"]
    rows = {entry.query_id: entry.row_count for entry in report.entries}
    assert all(rows.values()), rows
    assert rows["longest_track_per_genre"] == 25  # one row for each genre
    assert rows["agents_by_tickets_resolved"] and rows["most_viewed_pages"]

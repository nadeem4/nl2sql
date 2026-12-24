"""The demo's verified queries run on its databases, and answer the starters a generated plan gets wrong."""
import sqlite3
from contextlib import closing

import pytest

from nl2sql import NL2SQL
from nl2sql.config.project import demo_config
from nl2sql.datasets import CHINOOK_DB_PATH
from nl2sql.datasets.demo import DEMO_CURATED


def test_every_verified_query_of_the_demo_returns_rows(tmp_path):
    with NL2SQL(demo_config(path=tmp_path / "state")) as engine:
        report = engine.curated.test()

    assert report.ok, [e for e in report.entries if e.status != "PASS"]
    rows = {entry.query_id: entry.row_count for entry in report.entries}
    assert all(rows.values()), rows


@pytest.mark.parametrize("datasource, query_id, params, count, first", [
    ("chinook", "longest_track_per_genre", {}, 25, ("TV Shows", "Occupation / Precipice", 88.12)),
    ("chinook", "playlists_by_genre_count", {"genres": 3}, 5, (1, "Music", 20)),
    ("chinook", "employees_by_customers_supported", {}, 3, ("Jane Peacock", 21)),
    ("chinook", "monthly_revenue_by_country", {"year": 2013, "country": "USA"}, 9, ("2013-02", 13.86)),
    ("support", "agents_by_tickets_resolved", {}, 10, ("Diego Santos", "Accounts", 25)),
    ("webanalytics", "most_viewed_pages", {"n": 10, "year": 2013}, 10, ("/pricing", "Pricing", 40)),
    ("webanalytics", "monthly_purchases", {"year": 2013}, 5, ("2013-02", 1)),
])
def test_a_verified_starter_gives_the_right_rows(datasource, query_id, params, count, first):
    queries = {q["id"]: q for q in DEMO_CURATED["datasources"][datasource]["verified_queries"]}
    with closing(sqlite3.connect(CHINOOK_DB_PATH.with_name(f"{datasource}.sqlite"))) as db:
        rows = db.execute(queries[query_id]["sql"], params).fetchall()

    assert (len(rows), rows[0]) == (count, first)

"""Fake-LLM payloads for the Chinook demo, keyed the way `FakeLLMServer` dispatches.

Every table, column and value below is real Chinook: `Customer` has 59 rows and
`Album` carries a declared foreign key to `Artist`, which is what makes the
second scenario worth having. The manufacturing DDL these replaced declared no
foreign keys at all, so no end-to-end test ever drove a join through
`LogicalValidatorNode`'s relationship check.
"""
import re

from nl2sql.testing.fake_llm import Rule

# The datasource resolver's answerability check, the first LLM call of every
# run. Every question below is about Chinook, so each rule set says so.
ANSWERABLE = Rule("AnswerabilityResponse", {"answerable_datasource_ids": ["chinook"],
                                            "reason": "The question is about the music store's data."})

COUNT_CUSTOMERS_DECOMPOSER = {
    "sub_queries": [{
        "id": "sq1", "datasource_id": "chinook",
        "intent": "How many customers are there",
        "metrics": [{"name": "customer_count", "aggregation": "count"}],
        "filters": [], "group_by": [],
        "expected_schema": [{"name": "customer_count", "dtype": "int"}],
    }],
    "combine_groups": [{"group_id": "g1", "operation": "standalone",
                        "inputs": [{"subquery_id": "sq1"}], "join_keys": []}],
    "post_combine_ops": [], "unmapped_subqueries": [],
}

COUNT_CUSTOMERS_PLAN = {
    "query_type": "READ", "distinct": False,
    "tables": [{"name": "Customer", "alias": "t1"}],
    "joins": [],
    "select_items": [{"alias": "customer_count",
                      "expr": {"kind": "func", "func_name": "COUNT", "is_aggregate": True,
                               "args": [{"kind": "column", "alias": "t1", "column_name": "CustomerId"}]}}],
    "group_by": [], "order_by": [],
    "reasoning": "Count rows in Customer.",
}


def count_customers_answer(prompt_text: str) -> dict:
    nums = re.findall(r"customer_count[^0-9]*(\d+)", prompt_text)
    n = nums[0] if nums else "?"
    return {"summary": f"There are {n} customers.", "format_type": "text",
            "content": f"There are {n} customers.", "warnings": []}


RULES_COUNT_CUSTOMERS = [
    ANSWERABLE,
    Rule("DecomposerResponse", COUNT_CUSTOMERS_DECOMPOSER),
    Rule("PlannerAnswer", COUNT_CUSTOMERS_PLAN),
    Rule("AggregatedResponse", count_customers_answer),
    Rule("plain", "Keep the same plan."),
]


ALBUMS_PER_ARTIST_DECOMPOSER = {
    "sub_queries": [{
        "id": "sq1", "datasource_id": "chinook",
        "intent": "Number of albums per artist",
        "metrics": [{"name": "album_count", "aggregation": "count"}],
        "filters": [], "group_by": [{"attribute": "artist name"}],
        "expected_schema": [{"name": "artist_name", "dtype": "string"},
                            {"name": "album_count", "dtype": "int"}],
    }],
    "combine_groups": [{"group_id": "g1", "operation": "standalone",
                        "inputs": [{"subquery_id": "sq1"}], "join_keys": []}],
    "post_combine_ops": [], "unmapped_subqueries": [],
}

# Album.ArtistId -> Artist.ArtistId is a real FOREIGN KEY in the vendored
# database, so `LogicalValidatorNode` must match this join against a declared
# relationship instead of rejecting it. The manufacturing DDL declared none, so
# a passing relationship match could not be told from a broken one end to end.
#
# The plan carries no ORDER BY and no literal filter, so it isolates the
# relationship check. The shape that used to fail -- an equality filter on a
# real value outside the sample -- is covered by ``RULES_JAZZ_TRACKS`` below.
ALBUMS_PER_ARTIST_PLAN = {
    "query_type": "READ", "distinct": False,
    "tables": [
        {"name": "Album", "alias": "t1"},
        {"name": "Artist", "alias": "t2"},
    ],
    "joins": [{
        "left_alias": "t1", "right_alias": "t2", "join_type": "inner",
        "condition": {"kind": "binary", "op": "=",
                      "left": {"kind": "column", "alias": "t1", "column_name": "ArtistId"},
                      "right": {"kind": "column", "alias": "t2", "column_name": "ArtistId"}},
    }],
    "select_items": [
        {"alias": "artist_name",
         "expr": {"kind": "column", "alias": "t2", "column_name": "Name"}},
        {"alias": "album_count",
         "expr": {"kind": "func", "func_name": "COUNT", "is_aggregate": True,
                  "args": [{"kind": "column", "alias": "t1", "column_name": "AlbumId"}]}},
    ],
    "group_by": [{"expr": {"kind": "column", "alias": "t2", "column_name": "Name"}}],
    "order_by": [],
    "reasoning": "Join Album to Artist on the declared foreign key and count albums per artist.",
}


def albums_per_artist_answer(_prompt_text: str) -> dict:
    return {"summary": "Album counts per artist.", "format_type": "text",
            "content": "Album counts per artist.", "warnings": []}


RULES_ALBUMS_PER_ARTIST = [
    ANSWERABLE,
    Rule("DecomposerResponse", ALBUMS_PER_ARTIST_DECOMPOSER),
    Rule("PlannerAnswer", ALBUMS_PER_ARTIST_PLAN),
    Rule("AggregatedResponse", albums_per_artist_answer),
    Rule("plain", "Keep the same plan."),
]


# The same plan with its join dropped: two tables and nothing connecting them.
# The generator cannot build it, and until the validator learned to say so this
# surfaced one node later as a terminal SQL_GEN_FAILED -- past the last retry
# edge, so the planner was never asked again.
ALBUMS_PER_ARTIST_PLAN_UNJOINED = {**ALBUMS_PER_ARTIST_PLAN, "joins": []}

# The planner's second prompt carries every error the first attempt produced,
# so the validator's own words select the corrected plan. Rules are matched in
# order and the first hit wins, so the unconditional broken plan must come last.
RULES_ALBUMS_PER_ARTIST_RETRY = [
    ANSWERABLE,
    Rule("DecomposerResponse", ALBUMS_PER_ARTIST_DECOMPOSER),
    Rule("PlannerAnswer", ALBUMS_PER_ARTIST_PLAN, when="never joined to the FROM table"),
    Rule("PlannerAnswer", ALBUMS_PER_ARTIST_PLAN_UNJOINED),
    Rule("AggregatedResponse", albums_per_artist_answer),
    Rule("plain", "Join Album to Artist on ArtistId."),
]


# ---------------------------------------------------------------------------
# The shape that `LogicalValidatorNode` used to block.
# ---------------------------------------------------------------------------

JAZZ_TRACKS_DECOMPOSER = {
    "sub_queries": [{
        "id": "sq1", "datasource_id": "chinook",
        "intent": "How many tracks are in the Jazz genre",
        "metrics": [{"name": "track_count", "aggregation": "count"}],
        "filters": [{"attribute": "genre name", "operator": "=", "value": "Jazz"}],
        "group_by": [],
        "expected_schema": [{"name": "track_count", "dtype": "int"}],
    }],
    "combine_groups": [{"group_id": "g1", "operation": "standalone",
                        "inputs": [{"subquery_id": "sq1"}], "join_keys": []}],
    "post_combine_ops": [], "unmapped_subqueries": [],
}

# `Genre.Name = 'Jazz'` is the literal-filter shape, and 'Jazz' is genuinely
# outside the five values the adapter samples for that column: all 25 genres
# occur once, so `_get_sample_values`' "five most frequent" tie-breaks to
# 'World', 'TV Shows', 'Soundtrack', 'Science Fiction', 'Sci Fi & Fantasy'.
# The validator used to read that sample as the column's whole domain and
# reject this correct filter with INVALID_PLAN_STRUCTURE.
JAZZ_TRACKS_PLAN = {
    "query_type": "READ", "distinct": False,
    "tables": [
        {"name": "Track", "alias": "t1"},
        {"name": "Genre", "alias": "t2"},
    ],
    "joins": [{
        "left_alias": "t1", "right_alias": "t2", "join_type": "inner",
        "condition": {"kind": "binary", "op": "=",
                      "left": {"kind": "column", "alias": "t1", "column_name": "GenreId"},
                      "right": {"kind": "column", "alias": "t2", "column_name": "GenreId"}},
    }],
    "select_items": [{"alias": "track_count",
                      "expr": {"kind": "func", "func_name": "COUNT", "is_aggregate": True,
                               "args": [{"kind": "column", "alias": "t1", "column_name": "TrackId"}]}}],
    "where": {"kind": "binary", "op": "=",
              "left": {"kind": "column", "alias": "t2", "column_name": "Name"},
              "right": {"kind": "literal", "value": "Jazz"}},
    "group_by": [], "order_by": [],
    "reasoning": "Count Track rows whose genre is Jazz.",
}


def jazz_tracks_answer(prompt_text: str) -> dict:
    nums = re.findall(r"track_count[^0-9]*(\d+)", prompt_text)
    n = nums[0] if nums else "?"
    return {"summary": f"There are {n} jazz tracks.", "format_type": "text",
            "content": f"There are {n} jazz tracks.", "warnings": []}


RULES_JAZZ_TRACKS = [
    ANSWERABLE,
    Rule("DecomposerResponse", JAZZ_TRACKS_DECOMPOSER),
    Rule("PlannerAnswer", JAZZ_TRACKS_PLAN),
    Rule("AggregatedResponse", jazz_tracks_answer),
    Rule("plain", "Keep the same plan."),
]


# ---------------------------------------------------------------------------
# A query the `viewer` role may not run: Customer and Invoice are sales data.
# ---------------------------------------------------------------------------

TOP_CUSTOMERS_DECOMPOSER = {
    "sub_queries": [{
        "id": "sq1", "datasource_id": "chinook",
        "intent": "Total spend per customer",
        "metrics": [{"name": "total_spend", "aggregation": "sum"}],
        "filters": [], "group_by": [{"attribute": "customer"}],
        "expected_schema": [{"name": "customer_id", "dtype": "int"},
                            {"name": "total_spend", "dtype": "float"}],
    }],
    "combine_groups": [{"group_id": "g1", "operation": "standalone",
                        "inputs": [{"subquery_id": "sq1"}], "join_keys": []}],
    "post_combine_ops": [], "unmapped_subqueries": [],
}

TOP_CUSTOMERS_PLAN = {
    "query_type": "READ", "distinct": False,
    "tables": [
        {"name": "Customer", "alias": "t1"},
        {"name": "Invoice", "alias": "t2"},
    ],
    "joins": [{
        "left_alias": "t2", "right_alias": "t1", "join_type": "inner",
        "condition": {"kind": "binary", "op": "=",
                      "left": {"kind": "column", "alias": "t2", "column_name": "CustomerId"},
                      "right": {"kind": "column", "alias": "t1", "column_name": "CustomerId"}},
    }],
    "select_items": [
        {"alias": "customer_id",
         "expr": {"kind": "column", "alias": "t1", "column_name": "CustomerId"}},
        {"alias": "total_spend",
         "expr": {"kind": "func", "func_name": "SUM", "is_aggregate": True,
                  "args": [{"kind": "column", "alias": "t2", "column_name": "Total"}]}},
    ],
    "group_by": [{"expr": {"kind": "column", "alias": "t1", "column_name": "CustomerId"}}],
    "order_by": [],
    "reasoning": "Sum invoice totals per customer.",
}

RULES_TOP_CUSTOMERS = [
    ANSWERABLE,
    Rule("DecomposerResponse", TOP_CUSTOMERS_DECOMPOSER),
    Rule("PlannerAnswer", TOP_CUSTOMERS_PLAN),
    Rule("AggregatedResponse", {"summary": "should not be called", "format_type": "text",
                                "content": "should not be called", "warnings": []}),
    Rule("plain", "Keep the same plan."),
]

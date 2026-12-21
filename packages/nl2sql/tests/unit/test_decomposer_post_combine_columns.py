"""A post-combine op reading a column the combine will not produce is retried, not run.

A recording run asked "Which customers bought jazz tracks but never rock?". The
decomposer split it into two sub-queries, each producing ``customer``, joined
them, and added a post-combine filter on ``bought_rock``. Both scans ran; then
the aggregation engine stopped the run with "Post-combine operation references
'bought_rock', which the combined result does not have. Available columns:
customer." Nothing after the decomposer can retry a decomposition, so the
check has to happen in the decomposer, where the model can be asked again
(CLAUDE.md: validation before generation).

The model is ``FakeLLMServer`` on the openai wire: no key, no network.
"""
from __future__ import annotations

from unittest.mock import MagicMock

import polars as pl
import pytest

from nl2sql.testing.runtime import fake_runtime
from nl2sql.aggregation.columns import combined_columns, input_order
from nl2sql.aggregation.engines.polars_duckdb import PolarsDuckdbEngine
from nl2sql.llm.wires import WIRES
from nl2sql.pipeline.nodes.datasource_resolver.schemas import DatasourceResolverResponse, ResolvedDatasource
from nl2sql.pipeline.nodes.decomposer.node import DecomposerNode
from nl2sql.pipeline.state import GraphState
from nl2sql.testing.fake_llm import FakeLLMServer, Rule

QUESTION = "Which customers bought jazz tracks but never rock?"


def _sub_query(sq_id, intent, columns):
    return {"id": sq_id, "datasource_id": "chinook", "intent": intent,
            "metrics": [], "filters": [], "group_by": [{"attribute": "customer"}],
            "expected_schema": [{"name": c, "dtype": "string"} for c in columns]}


def _decomposition(post_filter_attribute, expected_schema=("customer",)):
    return {
        "sub_queries": [_sub_query("sq_jazz", "customers who bought jazz tracks", expected_schema),
                        _sub_query("sq_rock", "customers who bought rock tracks", expected_schema)],
        "combine_groups": [{"group_id": "g1", "operation": "join",
                            "inputs": [{"subquery_id": "sq_jazz", "role": "left"},
                                       {"subquery_id": "sq_rock", "role": "right"}],
                            "join_keys": [{"left": "customer", "right": "customer"}]}],
        "post_combine_ops": [{"op_id": "op1", "target_group_id": "g1", "operation": "filter",
                              "filters": [{"attribute": post_filter_attribute, "operator": "=",
                                           "value": False}],
                              "expected_schema": [{"name": "customer", "dtype": "string"}]}],
        "unmapped_subqueries": [],
    }


BAD = _decomposition("bought_rock")
GOOD = _decomposition("customer")


def _run(payload):
    datasource = (payload("") if callable(payload) else payload)["sub_queries"][0]["datasource_id"]
    server = FakeLLMServer([Rule("DecomposerResponse", payload)]).start()
    try:
        llm = WIRES["openai"].build_client("gpt-5.4", 0.0, api_key="-".join(["fake", "decomposer", "key"]),
                                           base_url=server.base_url, tags=["decomposer"])
        ctx = fake_runtime(llm_registry=MagicMock())
        ctx.llm_registry.get_llm.return_value = llm
        state = GraphState(
            user_query=QUESTION,
            datasource_resolver_response=DatasourceResolverResponse(
                resolved_datasources=[ResolvedDatasource(datasource_id=datasource, metadata={})],
                allowed_datasource_ids=[datasource],
            ),
        )
        result = DecomposerNode(ctx)(state)
    finally:
        server.stop()
    prompts = ["\n".join(str(m.get("content") or "") for m in c["body"]["messages"]) for c in server.calls]
    return result, prompts


def test_a_post_combine_op_on_a_column_the_combine_lacks_is_asked_again():
    result, prompts = _run(lambda prompt: GOOD if "bought_rock" in prompt else BAD)

    assert len(prompts) == 2
    assert "'bought_rock'" in prompts[1] and "Available columns: customer" in prompts[1]
    assert not result.get("errors")
    assert result["execution_dag"] is not None
    [op] = result["decomposer_response"].post_combine_ops
    assert op.filters[0].attribute == "customer"


@pytest.mark.parametrize("payload, in_message", [
    (BAD, ["bought_rock", "Available columns: customer"]),
    ("SHARED", ["'total_revenue' is on both sides"]),
], ids=["missing_column", "ambiguous_column"])
def test_a_second_bad_answer_ends_the_run_in_the_decomposer_with_the_reason(payload, in_message):
    result, prompts = _run(SHARED if payload == "SHARED" else payload)

    assert len(prompts) == 3  # two retries (MAX_RETRIES), not a loop
    assert "execution_dag" not in result
    [error] = result["errors"]
    assert error.node == "decomposer"
    assert all(part in error.message for part in in_message)


def test_a_good_answer_is_asked_for_once():
    result, prompts = _run(GOOD)

    assert len(prompts) == 1
    assert not result.get("errors")


def test_without_an_expected_schema_the_columns_are_unknown_and_nothing_is_rejected():
    # A union: a join's keys must be in each side's expected_schema.
    payload = _decomposition("bought_rock", expected_schema=())
    payload["combine_groups"][0].update(operation="union", join_keys=[])
    result, prompts = _run(payload)

    assert len(prompts) == 1
    assert not result.get("errors")


# --- a name both joined sides share ---------------------------------------


def _ranked(left_columns, right_columns, sort_attribute, operation="join"):
    """Pagila 'top 5 films by revenue in the top category': a subset, its rows, one sort op."""
    def sq(sq_id, columns):
        return {"id": sq_id, "datasource_id": "pagila", "intent": sq_id, "metrics": [], "filters": [],
                "group_by": [{"attribute": "category"}],
                "expected_schema": [{"name": c, "dtype": "string"} for c in columns]}
    return {
        "sub_queries": [sq("sq_category", left_columns), sq("sq_film", right_columns)],
        "combine_groups": [{"group_id": "g1", "operation": operation,
                            "inputs": [{"subquery_id": "sq_category", "role": "left"},
                                       {"subquery_id": "sq_film", "role": "right"}],
                            "join_keys": [{"left": "category", "right": "category"}]}],
        "post_combine_ops": [{"op_id": "op1", "target_group_id": "g1", "operation": "sort",
                              "order_by": [{"attribute": sort_attribute, "direction": "desc"}], "limit": 5,
                              "expected_schema": [{"name": sort_attribute, "dtype": "string"}]}],
        "unmapped_subqueries": [],
    }


SHARED = _ranked(["category", "total_revenue"], ["category", "film", "total_revenue"], "total_revenue")
DISTINCT = _ranked(["category", "category_revenue"], ["category", "film", "film_revenue"], "film_revenue")


def test_a_sorted_column_both_joined_sides_have_is_asked_again():
    result, prompts = _run(lambda prompt: DISTINCT if "PREVIOUS ANSWER REJECTED" in prompt else SHARED)

    assert len(prompts) == 2
    feedback = prompts[1]
    assert "'total_revenue' is on both sides of the join on category" in feedback
    assert "sq_category" in feedback and "sq_film" in feedback
    assert "'total_revenue_right'" in feedback and "distinct names" in feedback
    assert not result.get("errors")
    [op] = result["decomposer_response"].post_combine_ops
    assert op.order_by[0].attribute == "film_revenue"


@pytest.mark.parametrize("payload, in_message", [
    (BAD, ["bought_rock", "Available columns: customer"]),
    (SHARED, ["'total_revenue' is on both sides"]),
], ids=["missing_column", "ambiguous_column"])
def test_a_second_bad_answer_ends_the_run_in_the_decomposer_with_the_reason(payload, in_message):
    result, prompts = _run(payload)

    assert len(prompts) == 3  # two retries (MAX_RETRIES), not a loop
    assert "execution_dag" not in result
    [error] = result["errors"]
    assert error.node == "decomposer"
    assert all(part in error.message for part in in_message)


def test_distinct_names_are_asked_for_once():
    result, prompts = _run(DISTINCT)

    assert len(prompts) == 1 and not result.get("errors")


def test_a_shared_name_the_op_does_not_read_passes():
    payload = _ranked(["category", "total_revenue"], ["category", "film", "total_revenue"], "film")

    result, prompts = _run(payload)

    assert len(prompts) == 1 and not result.get("errors")


def test_a_join_key_both_sides_have_is_not_ambiguous():
    payload = _ranked(["category", "total_revenue"], ["category", "film", "film_revenue"], "category")

    result, prompts = _run(payload)

    assert len(prompts) == 1 and not result.get("errors")


def test_a_compare_relies_on_matching_names_and_is_exempt():
    payload = _ranked(["category", "total_revenue"], ["category", "total_revenue"], "total_revenue",
                      operation="compare")

    result, prompts = _run(payload)

    assert len(prompts) == 1 and not result.get("errors")


def test_an_op_reading_both_copies_names_the_one_it_means_and_passes():
    payload = _ranked(["category", "total_revenue"], ["category", "film", "total_revenue"], "total_revenue")
    payload["post_combine_ops"][0]["order_by"].append({"attribute": "total_revenue_right", "direction": "desc"})

    result, prompts = _run(payload)

    assert len(prompts) == 1 and not result.get("errors")


def test_a_left_key_that_a_right_non_key_column_shares_a_name_with_is_ambiguous():
    # Joined on left.category = right.film_category; the right side also has a plain 'category'.
    payload = _ranked(["category", "total_revenue"], ["film_category", "category", "film_revenue"], "category")
    payload["combine_groups"][0]["join_keys"] = [{"left": "category", "right": "film_category"}]

    result, prompts = _run(payload)

    assert len(prompts) == 3
    assert "'category' is on both sides of the join on category" in prompts[1]


def test_the_message_shows_the_key_without_its_side_qualifier():
    payload = _ranked(["category", "total_revenue"], ["category", "film", "total_revenue"], "total_revenue")
    payload["combine_groups"][0]["join_keys"] = [{"left": "left.category", "right": "category"}]

    _, prompts = _run(payload)

    assert "join on category (" in prompts[1] and "left.category" not in prompts[1].split("PREVIOUS ANSWER")[1]


@pytest.mark.parametrize("operation, inputs, keys, ambiguous", [
    ("join", [["a", "b", "x", "y"], ["a", "b", "x"]],
     [{"left": "left.a", "right": "a"}, {"left": "b", "right": "right.b"}], ["x"]),
    ("join", [["category", "total", "a"], ["category", "total", "b"]],
     [{"left": "category", "right": "right.category"}], ["total"]),
    ("compare", [["category", "total", "a"], ["category", "total", "b"]],
     [{"left": "category", "right": "right.category"}], []),
    ("union", [["category", "total", "a"], ["category", "total", "b"]],
     [{"left": "category", "right": "right.category"}], []),
])
def test_ambiguous_columns_are_the_non_key_names_on_both_sides_of_a_join(operation, inputs, keys, ambiguous):
    from nl2sql.aggregation.columns import ambiguous_columns

    assert ambiguous_columns(operation, inputs, keys) == ambiguous


# --- the prediction matches the engine -------------------------------------------


@pytest.mark.parametrize("operation, frames, join_keys", [
    ("standalone", [{"customer": ["a"], "total": [1]}], []),
    ("union", [{"customer": ["a"]}, {"customer": ["b"]}], []),
    ("join", [{"customer": ["a"]}, {"customer": ["a"]}], [{"left": "customer", "right": "customer"}]),
    ("join", [{"customer": ["a"], "total": [1]}, {"customer": ["a"], "total": [2], "genre": ["x"]}],
     [{"left": "customer", "right": "right.customer"}]),
    ("join", [{"id": ["a"], "n": [1]}, {"cust": ["a"], "n": [2]}], [{"left": "id", "right": "cust"}]),
    ("compare", [{"customer": ["a"], "total": [1]}, {"customer": ["a"], "total": [2]}],
     [{"left": "customer", "right": "customer"}]),
])
def test_combined_columns_are_the_columns_the_engine_produces(operation, frames, join_keys):
    engine = PolarsDuckdbEngine.__new__(PolarsDuckdbEngine)
    inputs = [(str(i), pl.DataFrame(f)) for i, f in enumerate(frames)]

    produced = engine.combine(operation, inputs, join_keys)

    assert combined_columns(operation, [list(f) for f in frames], join_keys) == produced.columns


def test_inputs_are_ordered_left_hand_roles_first():
    ordered = sorted([("right", "sq_a"), ("left", "sq_b")], key=lambda r: input_order(*r))

    assert ordered == [("left", "sq_b"), ("right", "sq_a")]

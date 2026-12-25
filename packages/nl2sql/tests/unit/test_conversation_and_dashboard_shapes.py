"""The shared shapes: config sections, what a result carries, and the dashboard and API models."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import TypeAdapter, ValidationError

from nl2sql.errors import ErrorCode, ErrorSeverity, PipelineError
from nl2sql.testing.config import make_config

NOW = datetime(2026, 10, 28, 12, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------------- config

def test_sections_can_be_included_from_their_own_file(tmp_path):
    (tmp_path / "conversations.yaml").write_text("context_turns: 5\nmax_age_days: null\n", encoding="utf-8")
    (tmp_path / "chat_tools.yaml").write_text("- chart\n- report\n", encoding="utf-8")
    (tmp_path / "dashboards.yaml").write_text("max_tiles: 6\n", encoding="utf-8")
    (tmp_path / "mcp.yaml").write_text("http: {port: 9000}\nauth: none\n", encoding="utf-8")
    config = make_config(tmp_path, conversations={"file": "conversations.yaml"},
                         chat_tools={"file": "chat_tools.yaml"}, dashboards={"file": "dashboards.yaml"},
                         mcp={"file": "mcp.yaml"})
    assert config.conversations.context_turns == 5 and config.conversations.max_age_days is None
    assert config.chat_tools == ["chart", "report"]
    assert config.dashboards.max_tiles == 6
    assert (config.mcp.http.port, config.mcp.auth) == (9000, "none")
    assert config.locate("chat_tools[0]") == ("chat_tools.yaml", "[0]")


# ---------------------------------------------------------------- the result carries a decomposition and kinds

def test_result_summary_carries_column_kinds():
    from nl2sql.events.catalog import ResultSummaryData
    from nl2sql.execution.artifacts.results import ResultSummary

    summary = ResultSummary(node_id="n", columns=["d", "total"], row_count=2)
    assert summary.column_kinds == {}, "the field defaults to empty; the artifact writer fills it"
    kinds = {"d": "temporal", "total": "number"}
    assert ResultSummary(node_id="n", column_kinds=kinds).column_kinds == kinds
    with pytest.raises(ValidationError):
        ResultSummary(node_id="n", column_kinds={"d": "date"})
    assert ResultSummaryData(**summary.model_dump()).column_kinds == {}, "the event carries it too"


def _decomposition():
    from nl2sql.pipeline.nodes.decomposer.schemas import CombineGroup, CombineInput, DecomposerResponse, SubQuery

    sub_query = SubQuery(id="sq1", datasource_id="ds", intent="Count the rows.")
    return DecomposerResponse(sub_queries=[sub_query], combine_groups=[
        CombineGroup(group_id="g1", operation="standalone", inputs=[CombineInput(subquery_id="sq1")])])


def test_query_result_decomposition_is_set_on_a_run_that_has_one():
    from nl2sql.query import QueryResult, result_from_state

    decomposition = _decomposition()
    assert QueryResult().decomposition is None
    assert result_from_state({"decomposer_response": decomposition}).decomposition == decomposition
    from_dict = result_from_state({"decomposer_response": decomposition.model_dump(mode="json")})
    assert from_dict.decomposition == decomposition, "LangGraph may hand back a plain dict"
    assert result_from_state({}).decomposition is None
    assert QueryResult.model_validate_json(from_dict.model_dump_json()).decomposition == decomposition


def test_a_run_a_hook_ended_withholds_its_decomposition_with_its_data():
    from nl2sql.errors import ErrorCode, ErrorSeverity, PipelineError
    from nl2sql.query import result_from_state

    denied = PipelineError(node="hook", message="no", severity=ErrorSeverity.ERROR, error_code=ErrorCode.HOOK_DENIED)
    result = result_from_state({"decomposer_response": _decomposition(), "errors": [denied]})
    assert result.decomposition is None


# ---------------------------------------------------------------- the models

def test_dashboard_edit_union_is_strict():
    from nl2sql.dashboards.models import EDIT_KINDS, DashboardEdit

    assert EDIT_KINDS == ("rename", "rename_tile", "set_tile_chart", "remove_tile", "arrange", "set_filters",
                          "set_schedule", "move", "add_tile", "replace_plan", "add_verified_tile", "add_saved_tile")
    edits = TypeAdapter(list[DashboardEdit])
    valid = [
        {"kind": "rename", "title": "Sales"},
        {"kind": "rename_tile", "tile_id": "t1", "title": "Revenue"},
        {"kind": "set_tile_chart", "tile_id": "t1", "chart": "bar"},
        {"kind": "remove_tile", "tile_id": "t1"},
        {"kind": "arrange", "layouts": [{"tile_id": "t1", "x": 0, "y": 0, "w": 2, "h": 2}]},
        {"kind": "set_filters", "filters": [{"id": "f", "label": "L", "column": "d.s.t.c", "kind": "text",
                                             "op": "in"}]},
        {"kind": "set_schedule", "every_minutes": 60},
        {"kind": "set_schedule", "every_minutes": None},
        {"kind": "move", "workspace_id": "w2"},
        {"kind": "add_tile", "title": "Revenue", "from_step": {"turn": 1, "step": 1}},
        {"kind": "replace_plan", "tile_id": "t1", "from_step": {"turn": 2, "step": 1}},
        {"kind": "add_verified_tile", "datasource_id": "shop", "verified_id": "top_products", "title": "Top"},
        {"kind": "add_saved_tile", "saved_id": "a1", "title": "Mine"},
    ]
    parsed = edits.validate_python(valid)
    assert [e.kind for e in parsed] == [v["kind"] for v in valid]
    assert {v["kind"] for v in valid} == set(EDIT_KINDS), "every kind is exercised"
    assert edits.validate_python(edits.dump_python(parsed, mode="json")) == parsed
    for bad in ({"kind": "delete_everything"}, {"title": "no kind"}, {"kind": "rename"},
                {"kind": "rename", "title": "x", "extra": 1}, {"kind": "set_tile_chart", "tile_id": "t",
                                                               "chart": "pie"},
                {"kind": "add_tile", "title": "t", "from_step": {"turn": 1}},
                {"kind": "add_tile", "title": "t", "from_step": {"turn": 1, "step": 1, "x": 2}}):
        with pytest.raises(ValidationError):
            edits.validate_python([bad])


def test_default_workspace_and_schedule_models_round_trip():
    from nl2sql.dashboards.models import DEFAULT_WORKSPACE_NAME, Schedule, ScheduleIdentity, Workspace

    assert DEFAULT_WORKSPACE_NAME == "General"
    workspace = Workspace(id="w1", name=DEFAULT_WORKSPACE_NAME, tenant_id="acme", user_id="ada", created_at=NOW)
    assert Workspace.model_validate_json(workspace.model_dump_json()) == workspace
    schedule = Schedule(every_minutes=15, identity=ScheduleIdentity(user_id="ada", tenant_id="acme",
                                                                    roles=["analyst", "viewer"]),
                        set_at=NOW, next_at=None, state="stopped",
                        error={"code": "SCHEDULE_IDENTITY_EXPIRED", "message": "Set it again."})
    again = Schedule.model_validate_json(schedule.model_dump_json())
    assert again == schedule and again.identity.roles == ["analyst", "viewer"] and again.next_at is None
    assert again.error["code"] == "SCHEDULE_IDENTITY_EXPIRED"
    with pytest.raises(ValidationError):
        Schedule(every_minutes=0, identity=schedule.identity, set_at=NOW, next_at=None, state="active")
    with pytest.raises(ValidationError):
        Schedule(every_minutes=15, identity=schedule.identity, set_at=NOW, next_at=None, state="paused")


def test_a_chart_plan_holds_one_whole_run_or_a_verified_query():
    from nl2sql.approvals import VerifiedRef
    from nl2sql.dashboards.models import ChartPlan

    whole = ChartPlan(decomposition=_decomposition().model_dump(mode="json"), plans={"sq1": {"tables": []}})
    assert ChartPlan.model_validate_json(whole.model_dump_json()) == whole
    verified = ChartPlan(verified=VerifiedRef(id="v1", params={"year": 2013}), verified_datasource_id="ds1")
    assert verified.verified.params == {"year": 2013}
    for bad in ({}, {"decomposition": {}, "plans": {}, "verified": VerifiedRef(id="v")},
                {"verified": VerifiedRef(id="v")},  # a verified query names its datasource
                {"decomposition": {"sub_queries": []}}, {"plans": {"sq1": {}}}):
        with pytest.raises(ValidationError):
            ChartPlan(**bad)


def test_a_stored_query_holds_a_plan_or_a_verified_query():
    from nl2sql.approvals import VerifiedRef
    from nl2sql.dashboards.models import StoredQuery

    assert StoredQuery(sub_query_id="sq1", datasource_id="ds", plan={"tables": []}).verified is None
    assert StoredQuery(sub_query_id="sq1", datasource_id="ds", verified=VerifiedRef(id="v1")).plan is None
    for bad in ({}, {"plan": {}, "verified": VerifiedRef(id="v1")}):
        with pytest.raises(ValidationError):
            StoredQuery(sub_query_id="sq1", datasource_id="ds", **bad)


def test_a_tile_layout_stays_on_the_four_column_grid():
    from nl2sql.dashboards.models import TileLayout

    assert TileLayout(x=3, y=0, w=1, h=1).x == 3 and TileLayout(x=0, y=0, w=4, h=1).w == 4
    assert TileLayout(x=2, y=0, w=2, h=1).w == 2
    for x, w in ((3, 2), (1, 4), (2, 3)):
        with pytest.raises(ValidationError):
            TileLayout(x=x, y=0, w=w, h=1)


def test_api_key_events_say_whose_key_it_was():
    from nl2sql.events.catalog import ApiKeyCreated, ApiKeyRevoked

    revoked = ApiKeyRevoked(key_id="ab12cd34", user_id="ada", tenant_id="acme", roles=["admin"], by="root")
    assert set(ApiKeyRevoked.model_fields) == set(ApiKeyCreated.model_fields)
    assert (revoked.user_id, revoked.tenant_id, revoked.roles) == ("ada", "acme", ["admin"])


def test_api_types_candidate_and_api_key():
    from nl2sql.datasources.models import Candidate
    from nl2sql.policies.keys import ApiKey
    from nl2sql_sdk.discovery import Found

    candidate = Candidate(type="sqlite", title="SQLite", found=Found(kind="file", value="./sales.db"),
                          connection={"path": "./sales.db", "password": "hunter2"}, missing=[], installed=True,
                          install_hint="")
    assert "hunter2" not in repr(candidate) and "hunter2" not in str(candidate), "repr masks secret fields"
    assert candidate.connection["password"] == "hunter2", "the value itself is kept"
    key = ApiKey(id="ab12cd34", label="ci", user_id="u", tenant_id=None, roles=["analyst"], created_at=NOW,
                 created_by="admin", revoked_at=None)
    assert ApiKey.model_validate_json(key.model_dump_json()) == key
    assert "secret" not in ApiKey.model_fields and "hash" not in ApiKey.model_fields, "never the secret"
    with pytest.raises(ValidationError):
        ApiKey.model_validate({**key.model_dump(), "secret": "x"})


def test_discoverable_adapter_is_an_optional_protocol():
    from nl2sql_sdk.discovery import DiscoverableAdapter, Found

    class Finds:
        file_suffixes = (".sqlite",)
        default_ports = ()
        url_schemes = ("sqlite",)

        @classmethod
        def connection_for(cls, found):
            return {"path": found.value} if found.kind == "file" else None

    assert isinstance(Finds, DiscoverableAdapter)
    assert not isinstance(type("Plain", (), {}), DiscoverableAdapter), "an adapter without it is never found"
    assert Finds.connection_for(Found(kind="file", value="a.sqlite")) == {"path": "a.sqlite"}
    with pytest.raises(ValidationError):
        Found(kind="socket", value="x")
    with pytest.raises(ValidationError):
        Found(kind="file", value="a.sqlite", surprise=1)

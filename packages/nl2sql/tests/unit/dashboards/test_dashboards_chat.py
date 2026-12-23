"""Dashboard edits from the manual facade and from the chat tool, and the drafts a conversation gets."""
from __future__ import annotations

from typing import Any, Dict, List, get_args

import pytest

from nl2sql.chat.tools.dashboard_edit import DashboardEditArgs
from nl2sql.common.errors import ConversationNotFound
from nl2sql.dashboards.models import (
    AddSavedTile, AddTile, AddVerifiedTile, Arrange, Dashboard, DashboardFilter, EDIT_KINDS, MoveDashboard,
    RemoveTile, RenameDashboard, RenameTile, ReplacePlan, SetFilters, SetSchedule, SetTileChart, StepRef,
    TileArrangement,
)

# The fixtures and helpers of the conversation and dashboard tests.
from test_chat_dashboards import answer, drafts, runs, tool  # noqa: F401
from test_conversations import ANA, BOB, ask, engine, make, model, reply, server, started  # noqa: F401
from test_dashboards_refresh import seed


# ---------------------------------------------------------------- no model call, parity, the facade

def test_every_manual_edit_is_available_through_dashboard_edit():
    from nl2sql import DashboardEdit

    members = get_args(get_args(DashboardEdit)[0])  # the union behind the Annotated discriminator
    assert {m.model_fields["kind"].default for m in members} == set(EDIT_KINDS)
    one_of_each = {
        "rename": RenameDashboard(title="T"), "rename_tile": RenameTile(tile_id="t1", title="T"),
        "set_tile_chart": SetTileChart(tile_id="t1", chart="bar"), "remove_tile": RemoveTile(tile_id="t1"),
        "arrange": Arrange(layouts=[TileArrangement(tile_id="t1", x=0, y=0, w=2, h=2)]),
        "set_filters": SetFilters(filters=[]), "set_schedule": SetSchedule(every_minutes=60),
        "move": MoveDashboard(workspace_id="w"), "add_tile": AddTile(title="T", from_step=StepRef(turn=1, step=1)),
        "replace_plan": ReplacePlan(tile_id="t1", from_step=StepRef(turn=1, step=1)),
        "add_verified_tile": AddVerifiedTile(datasource_id="d", verified_id="v", title="T"),
        "add_saved_tile": AddSavedTile(saved_id="a", title="T")}
    assert set(one_of_each) == {m.model_fields["kind"].default for m in members}, "a new edit needs a case here"
    for kind, edit_ in one_of_each.items():
        parsed = DashboardEditArgs.model_validate({"edits": [edit_.model_dump(mode="json")]})
        assert parsed.edits == [edit_], kind

def test_chat_and_facade_edits_give_the_same_dashboard(engine):
    ws = engine.workspaces.create("Sales", user_context=ANA)
    flt = DashboardFilter(id="f1", label="Country", column="ds1.public.customers.country", kind="text", op="in")
    edits = [RenameDashboard(title="Revenue"), RenameTile(tile_id="t1", title="Orders"),
             SetTileChart(tile_id="t1", chart="table"), SetFilters(filters=[flt]), SetSchedule(every_minutes=60),
             MoveDashboard(workspace_id=ws.id), RemoveTile(tile_id="t2")]
    for did in ("by_hand", "by_chat"):
        seed(engine, did)
    by_hand = engine.dashboards.edit("by_hand", edits, user_context=ANA)
    cid = started(engine, dashboard_id="by_chat").id

    tool(engine, cid, "dashboard_edit", {"edits": [e.model_dump(mode="json") for e in edits]})

    by_chat = engine.dashboards.get("by_chat", user_context=ANA)
    def comparable(d: Dashboard) -> Dict[str, Any]:
        return d.model_dump(mode="json", exclude={"id", "title", "created_at", "updated_at", "schedule"}) \
            | {"title": d.title, "every": d.schedule.every_minutes, "identity": d.schedule.identity.user_id}
    assert comparable(by_chat) == comparable(by_hand)
    assert by_chat.title == "Revenue" and [t.id for t in by_chat.tiles] == ["t1"] and by_chat.workspace_id == ws.id


def test_changing_data_is_not_a_manual_facade_method(engine, runs):
    seed(engine)
    # Without a conversation to read a stored step from, the edits that change data are refused.
    for edit_ in (AddTile(title="X", from_step=StepRef(turn=1, step=1)),):
        with pytest.raises(ValueError, match="only in a conversation"):
            engine.dashboards.edit("d1", [edit_], user_context=ANA)
    assert runs.checks == []


def test_edit_reads_steps_only_from_the_callers_own_conversation(engine, runs):
    seed(engine)
    cid = started(engine, BOB).id
    theirs = engine.conversations.get(cid, user_context=BOB)

    with pytest.raises(ValueError, match="not the caller's"):
        engine.dashboards.edit("d1", [AddTile(title="X", from_step=StepRef(turn=1, step=1))], user_context=ANA,
                               conversation=theirs)


# ---------------------------------------------------------------- the draft, pin, ownership

def test_create_draft_is_an_empty_private_draft(engine):
    cid = started(engine).id
    board = engine.dashboards.create_draft(user_context=ANA, conversation_id=cid)

    assert (board.status, board.tiles, board.conversation_id, board.title) == ("draft", [], cid, "New dashboard")
    assert (board.tenant_id, board.user_id) == ("acme", "ana")
    assert engine.dashboards.list(user_context=BOB, status="draft") == []
    with pytest.raises(TypeError):
        engine.dashboards.create_draft(user_context=None)
    with pytest.raises(ValueError, match="title"):
        engine.dashboards.create_draft(title="  ", user_context=ANA)


# ---------------------------------------------------------------- drafts and the edit lock

def test_create_draft_needs_a_conversation_of_the_caller(engine):
    theirs = started(engine, BOB).id

    with pytest.raises(ConversationNotFound):
        engine.dashboards.create_draft(user_context=ANA, conversation_id=theirs)
    with pytest.raises(ConversationNotFound):
        engine.dashboards.create_draft(user_context=ANA, conversation_id="nope")
    assert drafts(engine) == []


def test_the_edit_lock_lasts_as_long_as_its_checks(engine, model, runs, monkeypatch):
    cid = started(engine).id
    model.say(ask("Orders?"), reply("Here."))
    engine.conversations.ask(cid, "Orders please", user_context=ANA)
    conversation = engine.conversations.get(cid, user_context=ANA)
    board = engine.dashboards.create_draft(user_context=ANA)
    state = engine._runtime.state
    ttls: List[int] = []
    real = state.lock

    def spy(name, ttl, *args, **kwargs):
        ttls.append(ttl)
        return real(name, ttl, *args, **kwargs)

    monkeypatch.setattr(state, "lock", spy)
    one = int(engine._runtime.settings.pipeline.timeout_s) + 10

    engine.dashboards.edit(board.id, [RenameDashboard(title="X")], user_context=ANA)
    adds = [AddTile(title=f"T{i}", from_step=StepRef(turn=1, step=1)) for i in range(3)]
    engine.dashboards.edit(board.id, adds, user_context=ANA, conversation=conversation)

    assert ttls[0] == one and ttls[1] == int(engine._runtime.settings.pipeline.timeout_s * 3) + 10


def test_a_step_with_no_result_is_not_counted_when_picking_a_step():
    from datetime import datetime, timezone
    from nl2sql.chat.models import Conversation, ToolCall, ToolStep, Turn
    from nl2sql.dashboards.edits import plan_from_step

    call = ToolCall(name="ask", args={"question": "q"})
    skipped = ToolStep(call=call, status="error", question="no result", error={"code": "X", "message": "x"})
    kept = ToolStep(call=call, status="ok", question="with result", result=answer())
    at = datetime.now(timezone.utc)
    conversation = Conversation(id="c", title="t", created_at=at, updated_at=at, turns=[
        Turn(index=1, at=at, kind="message", text="t", steps=[skipped, kept], status="answered")])

    question, _ = plan_from_step(conversation, StepRef(turn=1, step=1))

    assert question == "with result", "a step with no result is not counted, as the chart tool does"

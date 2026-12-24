"""The conversation agent: one structured model call per step of a turn.

``block`` renders what the model sees as one JSON object; ``decide`` asks for a ``ModelStep`` and checks it
against the tools that exist, so a step the engine would refuse is sent back by the parse-and-retry of
``structured()`` instead of failing the turn.
"""
from __future__ import annotations

import json
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from pydantic import BaseModel, Field, ValidationError, create_model, model_validator

from nl2sql.api.query_api import tables_read
from nl2sql.clarify import ClarificationRequest
from nl2sql.common.errors import InvalidArgument
from nl2sql.common.strict import StrictModel
from nl2sql.chat.models import ModelStep, ToolCall, ToolOutput, ToolStep, Turn
from nl2sql.dashboards import Dashboard, TileRun
from nl2sql.chat.prompts import CONVERSATION_PROMPT
from nl2sql.llm.wires import structured

AGENT = "conversation"


class AskArgs(StrictModel):
    """The ``ask`` tool's arguments. There is no SQL field: the engine plans, checks and generates."""

    question: str = Field(min_length=1, description="A question that can be answered with no other context.")
    choice: Optional[str] = Field(None, description="An option id of the pending question, when the user picked one.")


ASK_SPEC = {
    "name": "ask",
    "description": "Ask the database one question. The engine routes it, plans it, checks it against the "
                   "caller's permissions and runs it. You get the answer's summary, the columns and the status, "
                   "never the rows.",
    "args_schema": AskArgs.model_json_schema(),
}


def _dump(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def _output_view(output: ToolOutput) -> Dict[str, Any]:
    """A chat tool's output as the model sees it: its kind and title, and no data. A chart is its kind, why that
    kind and the columns; a diagram is its text (tables and joins); a report or JSON is not shown at all."""
    view: Dict[str, Any] = {"kind": output.kind, "title": output.title}
    if output.refs:
        view["refs"] = output.refs
    body = output.body
    if output.kind == "chart" and isinstance(body, dict):
        view["chart"] = {"kind": body.get("kind"), "reason": body.get("reason"),
                         "columns": (body.get("data") or {}).get("columns")}
    elif output.kind == "mermaid" and isinstance(body, str):
        view["diagram"] = body
    return view


def step_view(step: ToolStep) -> Dict[str, Any]:
    """A step as the model sees it: the call, its status and what it found, never rows."""
    view: Dict[str, Any] = {"tool": step.call.name, "args": step.call.args, "status": step.status}
    if step.question:
        view["question"] = step.question
    if step.output is not None:
        view["output"] = _output_view(step.output)
    result = step.result
    if result is not None:
        view["summary"] = (result.final_answer or {}).get("summary")
        view["columns"] = list(dict.fromkeys(c for m in result.result_manifest for c in m.columns))
        view["datasources"] = sorted({sq.datasource_id for sq in result.sub_queries if sq.datasource_id})
        view["tables"] = tables_read(result)
    if step.error:
        view["error"] = step.error
    return view


def _turn_view(turn: Turn) -> Dict[str, Any]:
    return {"index": turn.index, "kind": turn.kind, "text": turn.text, "reply": turn.reply,
            "status": turn.status, "steps": [step_view(s) for s in turn.steps]}


def dashboard_view(dashboard: Dashboard, runs: Mapping[str, TileRun]) -> Dict[str, Any]:
    """The dashboard a conversation is building or editing, as the model sees it: what each chart is called, asks and
    shows (its last status), never a plan or a row. A chart that needs fixing or is denied carries the reason, which
    is how the model knows which chart to replace and why."""
    tiles = []
    for tile in dashboard.tiles:
        run = runs.get(tile.id)
        view: Dict[str, Any] = {"id": tile.id, "title": tile.title, "question": tile.question, "chart": tile.chart,
                                "status": run.status if run else None}
        if run is not None and run.status in ("needs_fixing", "denied") and run.error:
            view["error"] = str(run.error.get("message") or "")[:300]
        tiles.append(view)
    shown: Dict[str, Any] = {"id": dashboard.id, "title": dashboard.title, "status": dashboard.status, "tiles": tiles}
    if dashboard.filters:
        shown["filters"] = [{"id": f.id, "label": f.label} for f in dashboard.filters]
    if dashboard.schedule is not None:
        shown["schedule_every_minutes"] = dashboard.schedule.every_minutes
    return shown


def block(turns: Sequence[Turn], text: str, *, context_turns: int, pending: Optional[ClarificationRequest],
          tools: Sequence[Mapping[str, Any]], calls_left: int, this_turn: Sequence[ToolStep],
          dashboard: Optional[Mapping[str, Any]] = None) -> str:
    """The human message: ``[USER_QUERY]``, ``[CONVERSATION]`` (one JSON object), then ``[USER_TEXT]`` (the text
    as a JSON string).

    Every piece of earlier text, the new text included, is a JSON string value, so none of it can start a
    line of its own or pass for a marker. ``[USER_QUERY]`` is the one-line key a recorded step is found by
    (``nl2sql.llm.replay.extract_question``): the text with its turn and step number, since the same message
    is answered differently at each step of a turn, and the steps of this turn that failed: a reply recorded from
    rows must not be replayed to a caller who was refused them.
    """
    state = {
        "turns": [_turn_view(t) for t in turns[-context_turns:]],
        "pending": None if pending is None else {
            "question": pending.question, "phrase": pending.phrase,
            "options": [{"id": o.id, "label": o.label} for o in pending.options]},
        "tools": list(tools) if calls_left > 0 else [],
        "tool_calls_left": calls_left,
        "this_turn": [step_view(s) for s in this_turn],
    }
    if dashboard is not None:  # the one the dashboard tools change; absent when the conversation has none
        state["dashboard"] = dashboard
    failed = "".join(f", step {i} failed" for i, step in enumerate(this_turn, 1) if step.status != "ok")
    key = f"{_dump(text)} (turn {len(turns) + 1}, step {len(this_turn) + 1}{failed})"
    return f"[USER_QUERY]\n{key}\n\n[CONVERSATION]\n{_dump(state)}\n\n[USER_TEXT]\n{_dump(text)}"


def check_call(call: ToolCall, tools: Mapping[str, type], option_ids: Sequence[str], *, offered: bool) -> None:
    try:
        if call.name == "ask" and not offered:
            args = AskArgs.model_validate(call.args)
            if args.choice is not None and args.choice not in option_ids:
                shown = ", ".join(option_ids) or "none: nothing is pending"
                raise InvalidArgument(f"'{args.choice}' is not an option of the pending question ({shown}).")
        elif call.name in tools:
            tools[call.name].model_validate(call.args)
        else:
            names = ", ".join(["ask", *tools]) if not offered else ", ".join(tools) or "none"
            raise InvalidArgument(f"'{call.name}' is not {'a tool you may offer' if offered else 'an enabled tool'}; "
                             f"the {'offerable' if offered else 'enabled'} tools are: {names}.")
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'args'}: {e['msg']}" for e in exc.errors())
        raise InvalidArgument(f"The arguments of '{call.name}' are not valid: {problems}.") from None


def checked_step(tools: Mapping[str, type], option_ids: Sequence[str], calls_left: int) -> type:
    """``ModelStep`` with the checks that need the turn's context: tool names, argument schemas, option ids."""

    def _context(self: ModelStep) -> ModelStep:
        if self.call is not None:
            if calls_left <= 0:
                raise ValueError("No tool calls are left in this turn: reply to the user.")
            check_call(self.call, tools, option_ids, offered=False)
        for offer in self.offers:
            check_call(offer, tools, option_ids, offered=True)
        return self

    return create_model("ModelStep", __base__=ModelStep,
                        __validators__={"context": model_validator(mode="after")(_context)})


class ConversationAgent:
    """Asks the ``conversation`` agent's model what to do next."""

    def __init__(self, ctx: Any) -> None:
        self._registry = ctx.llm_registry

    def decide(self, message: str, schema: type, callbacks: List[Any]) -> ModelStep:
        """One model call: the step, parsed against ``schema`` (``checked_step``), retried on a miss.

        Raises:
            StructuredOutputError: the answer still did not match after the agent's parse retries.
        """
        chain = CONVERSATION_PROMPT | structured(self._registry.get_llm(AGENT), schema)
        answer: BaseModel = chain.invoke({"message": message}, config={
            "callbacks": callbacks, "metadata": {"langgraph_node": AGENT}})
        return ModelStep.model_validate(answer.model_dump())

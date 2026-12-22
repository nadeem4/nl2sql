"""The names and the strictness chat rests on: config, registry kind, codes, events, the tool protocol."""
from __future__ import annotations

from typing import ClassVar, get_args

import pytest
from pydantic import BaseModel, ValidationError

from nl2sql import ConfigError, Registry
from nl2sql.common.errors import ErrorCode, ErrorSeverity, PipelineError
from nl2sql.config.models import AgentName
from nl2sql.registry import GROUPS, INTERFACE_VERSIONS, RegistryError
from nl2sql.testing.config import make_config


@pytest.mark.parametrize("chat_tools", ["chart", ["chart", "chart"], [{"name": "chart"}]])
def test_chat_tools_config_values_are_checked(tmp_path, chat_tools):
    with pytest.raises(ConfigError):
        make_config(tmp_path, chat_tools=chat_tools)


def test_conversation_is_an_agent(tmp_path):
    assert "conversation" in get_args(AgentName)
    config = make_config(tmp_path, llm={"provider": "openai", "model": "gpt-test",
                                        "agents": {"conversation": {"model": "gpt-mini"}}})
    assert config.llm.agents["conversation"].model == "gpt-mini"


def test_registry_lists_chat_tools():
    assert GROUPS["chat_tool"] == "nl2sql.chat_tools"
    assert INTERFACE_VERSIONS["chat_tool"] == 1
    registry = Registry.empty()
    tool = type("Tool", (), {"interface_version": 1})
    registry.add_chat_tool("chart", tool)
    registry.chat_tool("report")(tool)
    assert registry.names("chat_tool") == ["chart", "report"]
    assert registry.load("chat_tool", "chart") is tool
    with pytest.raises(RegistryError, match="already registered"):
        registry.add_chat_tool("chart", tool)
    registry.add_chat_tool("old", type("Old", (), {"interface_version": 2}))
    with pytest.raises(RegistryError, match="chat tool interface 2; this engine needs 1"):
        registry.load("chat_tool", "old")
    with pytest.raises(RegistryError, match="Unknown chat tool 'chrat'. Did you mean 'chart'"):
        registry.load("chat_tool", "chrat")


NEVER_RETRIED = ["MODEL_STEP_INVALID", "CONVERSATION_TOO_LONG", "TILE_NEEDS_FIXING"]


@pytest.mark.parametrize("code", NEVER_RETRIED)
def test_conversation_codes_that_end_a_step_are_never_retried(code):
    error = PipelineError(node="n", message="m", severity=ErrorSeverity.ERROR, error_code=ErrorCode(code))
    assert not error.is_retryable


def test_conversation_events_carry_no_secret_and_no_row():
    from nl2sql.events.catalog import CATALOG

    CATALOG["conversation.step"].model(conversation_id="c", turn=1, tool="ask", status="ok", trace_id="t",
                                       args=["question"])
    CATALOG["conversation.turn"].model(conversation_id="c", turn=1, kind="message", status="answered",
                                       trace_id="t", steps=1)
    CATALOG["dashboard.refreshed"].model(dashboard_id="d", trigger="schedule", counts={"ok": 2}, filters=["f1"])
    CATALOG["mcp.denied"].model(reason="revoked", key_id="k1234567")
    with pytest.raises(ValidationError):
        CATALOG["mcp.denied"].model(reason="revoked", token="nl2sql_x_y")
    with pytest.raises(ValidationError):
        CATALOG["conversation.step"].model(conversation_id="c", turn=1, tool="ask", status="ok", rows=[[1]])
    with pytest.raises(ValidationError):
        CATALOG["api_key.created"].model(key_id="k", user_id="u", roles=[], secret="s")


def test_a_chat_tool_is_a_protocol_a_plugin_satisfies():
    from nl2sql.chat.tools import ChatTool, ToolOutput

    class Args(BaseModel):
        turn: int | None = None

    class Echo:
        interface_version: ClassVar[int] = 1
        description: ClassVar[str] = "Echo."
        args_model: ClassVar[type[BaseModel]] = Args

        def __call__(self, ctx, args):
            return ToolOutput(kind="json", title="Echo", body={"turn": args.turn})

    assert isinstance(Echo(), ChatTool)
    assert not isinstance(object(), ChatTool)
    assert Echo()(None, Args(turn=2)).body == {"turn": 2}
    with pytest.raises(ValidationError):
        ToolOutput(kind="pdf", title="x", body="x")


def test_a_model_step_is_exactly_one_of_a_reply_and_a_call():
    from nl2sql.chat.models import ModelStep, ToolCall

    call = ToolCall(name="ask", args={"question": "q"})
    assert ModelStep(reply="hi").call is None and ModelStep(call=call).reply is None
    assert ModelStep(reply="hi", offers=[call]).offers == [call], "offers go with a reply"
    for bad in ({}, {"reply": "hi", "call": call}, {"call": call, "offers": [call]}):
        with pytest.raises(ValidationError):
            ModelStep(**bad)

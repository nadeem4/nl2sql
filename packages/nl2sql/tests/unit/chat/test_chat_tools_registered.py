"""The built-in chat tools are registered by their entry points."""
from __future__ import annotations

from nl2sql import Registry


def test_the_chat_tool_entry_points_are_registered():
    registry = Registry.default()
    assert registry.names("chat_tool") == sorted(["chart", "diagram", "report", "dashboard_edit", "dashboard_pin"])

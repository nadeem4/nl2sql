"""Chat: model-led conversations over the database, as stored turns, and the tools a turn can call."""
import importlib

_EXPORTS = {
    "nl2sql.chat.models": ("Conversation", "ToolStep"),
    "nl2sql.chat.runner": ("build_chat_tools",),
    "nl2sql.chat.service": ("Conversations",),
    "nl2sql.chat.store": ("ConversationStore",),
}
_LAZY = {name: module for module, names in _EXPORTS.items() for name in names}


def __getattr__(name):
    if name in _LAZY:
        return getattr(importlib.import_module(_LAZY[name]), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = list(_LAZY)

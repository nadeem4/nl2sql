"""The context a run carries to its hooks."""
from contextvars import ContextVar
from typing import Optional

# The conversation whose turn is running a question; hooks see it as ``HookContext.conversation_id``.
current_conversation_id: ContextVar[Optional[str]] = ContextVar("current_conversation_id", default=None)

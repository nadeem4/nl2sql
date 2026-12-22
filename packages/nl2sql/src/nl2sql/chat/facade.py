"""``engine.conversations``, a model-led conversation over the database, and ``engine.chat_tools``, the tools
a conversation can call.

The logic is ``nl2sql.chat.service``. Every method of a conversation takes the caller keyword-only and
required, so an app that forgot it fails closed.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, Iterator, List, Optional, Sequence, Union

from nl2sql.chat.models import Conversation, ConversationInfo, Turn
from nl2sql.chat.runner import describe
from nl2sql.chat.service import Conversations
from nl2sql.chat.tools import ChatToolInfo
from nl2sql.policies import UserContext
from nl2sql.runtime import Runtime

if TYPE_CHECKING:
    from nl2sql import QueryResult
    from nl2sql.public_api import NL2SQL
    from nl2sql.common.cancellation import CancellationToken
    from nl2sql.hooks.approval import Approval
    from nl2sql.llm.override import LLMOverride
    from nl2sql_sdk.events import Event


class ConversationsAPI:
    """``engine.conversations``. Internal: reach it through ``NL2SQL``."""

    def __init__(self, ctx: Runtime, engine: "NL2SQL"):
        self._ctx = ctx
        self._service = Conversations(ctx, engine)  # a chat tool is handed the engine, the public facade

    def start(self, *, user_context: UserContext, datasource_id: Optional[str] = None,
              dashboard_id: Optional[str] = None) -> Conversation:
        """A new, empty conversation owned by the caller; with ``dashboard_id``, one that edits that saved
        dashboard. Nothing runs."""
        return self._service.start(user_context=user_context, datasource_id=datasource_id, dashboard_id=dashboard_id)

    def ask(self, conversation_id: str, text: Optional[str] = None, *, user_context: UserContext,
            choice: Optional[str] = None, execute: bool = True,
            cancellation_token: Optional["CancellationToken"] = None,
            llm_override: Optional["LLMOverride"] = None) -> Turn:
        """One turn: the model's loop, stored. ``choice`` is an option id of the pending clarification, given
        instead of ``text``; it re-asks with no model call. ``llm_override`` puts the whole turn, the
        model's own steps and every run it asks for, on the caller's keys and models; it is never stored."""
        return self._service.ask(conversation_id, text, user_context=user_context, choice=choice, execute=execute,
                                  cancellation_token=cancellation_token, llm_override=llm_override)

    def stream(self, conversation_id: str, text: Optional[str] = None, *, user_context: UserContext,
               choice: Optional[str] = None, execute: bool = True,
               llm_override: Optional["LLMOverride"] = None) -> Iterator["Event"]:
        """As ``ask``, yielding the caller-safe run events of each ``ask`` step, with ``conversation.step``
        after each step and ``conversation.turn`` as the terminal event."""
        return self._service.stream(conversation_id, text, user_context=user_context, choice=choice, execute=execute,
                                    llm_override=llm_override)

    def retry(self, conversation_id: str, *, user_context: UserContext,
              approvals: Sequence[Union["Approval", str]] = (), llm_override: Optional["LLMOverride"] = None) -> Turn:
        """Re-runs the last ``ask`` step's question as a new turn of kind ``retry``, with no model call of the
        conversation's own (the run's steps use ``llm_override`` when given).

        ``approvals`` are ``Approval`` objects or request ids (``engine.approvals``); ``run_query`` resolves them."""
        return self._service.retry(conversation_id, user_context=user_context, approvals=approvals,
                                   llm_override=llm_override)

    def tool(self, conversation_id: str, name: str, args: Optional[Dict[str, Any]] = None, *,
             user_context: UserContext) -> Turn:
        """Calls a registry chat tool by name as a turn of kind ``tool``, with no model call."""
        return self._service.tool(conversation_id, name, args, user_context=user_context)

    def ask_only(self, conversation_id: str, question: str, *, user_context: UserContext,
                 choice: Optional[str] = None, cancellation_token: Optional["CancellationToken"] = None) -> "QueryResult":
        """Runs only the ``ask`` tool, stored as a turn of kind ``tool``, with no model call of its own. A cancelled
        ``cancellation_token`` stops the run at its next step."""
        return self._service.ask_only(conversation_id, question, user_context=user_context, choice=choice,
                                      cancellation_token=cancellation_token)

    def report(self, conversation_id: str, *, user_context: UserContext, turns: Optional[List[int]] = None,
               title: Optional[str] = None, include_rows: bool = True) -> str:
        """The Markdown report of the conversation's answered questions, with no model call. The rows are read
        from the results when asked for; ``include_rows=False`` leaves them (and the chart takeaway) out, which
        is how the ``report`` tool stores it."""
        return self._service.report(conversation_id, user_context=user_context, turns=turns, title=title,
                                    include_rows=include_rows)

    def get(self, conversation_id: str, *, user_context: UserContext) -> Conversation:
        """One conversation, with its turns.

        Raises:
            ConversationNotFound: it does not exist or is not the caller's.
        """
        return self._service.get(conversation_id, user_context=user_context)

    def list(self, *, user_context: UserContext, limit: int = 20) -> List[ConversationInfo]:
        """The caller's conversations, newest first."""
        return self._service.list(user_context=user_context, limit=limit)

    def delete(self, conversation_id: str, *, user_context: UserContext) -> None:
        """Deletes it and its turns; its results stay until their own retention."""
        self._service.delete(conversation_id, user_context=user_context)


class ChatToolsAPI:
    """``engine.chat_tools``. Internal: reach it through ``NL2SQL``."""

    def __init__(self, ctx: Runtime):
        self._ctx = ctx

    def list(self) -> List[ChatToolInfo]:
        """The enabled chat tools, in the order ``chat_tools:`` names them: name, description and the JSON
        Schema of their arguments. ``ask`` is the conversation's own and is not listed."""
        return describe(self._ctx.chat_tools)

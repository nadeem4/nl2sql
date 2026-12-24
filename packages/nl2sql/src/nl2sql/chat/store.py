"""Conversations in the state store: ownership, and the rule that a stored result has no rows."""
from __future__ import annotations

from datetime import datetime
from typing import Any, ContextManager, List

from nl2sql.errors import ConversationNotFound
from nl2sql.chat.models import Conversation, ConversationInfo, ToolStep
from nl2sql.ownership import Owner, owned_by
from nl2sql.query import QueryResult


def strip_rows(result: QueryResult) -> QueryResult:
    """``result`` as a stored step keeps it: everything but the rows of its sub-queries."""
    return result.model_copy(update={"sub_queries": [sq.model_copy(update={"rows": None})
                                                      for sq in result.sub_queries]})


def strip_output_rows(step: ToolStep) -> ToolStep:
    """``step`` as it is stored: a chart output keeps its spec and columns but not its rows; a client draws
    the chart again through ``engine.results.chart``."""
    output = step.output
    if output is None or not isinstance(output.body, dict) or not isinstance(output.body.get("data"), dict):
        return step
    body = {**output.body, "data": {**output.body["data"], "rows": []}}
    return step.model_copy(update={"output": output.model_copy(update={"body": body})})


class ConversationStore:
    """The state store's conversation documents as models. A conversation is another owner's: not found."""

    def __init__(self, state: Any) -> None:
        self._state = state

    def get(self, conversation_id: str, owner: Owner) -> Conversation:
        doc = self._state.get_conversation(conversation_id)
        if doc is None or not owned_by(owner, doc.get("tenant_id"), doc.get("user_id")):
            raise ConversationNotFound(f"No conversation '{conversation_id}' for this caller.")
        return Conversation.model_validate(doc)

    def put(self, conversation: Conversation) -> None:
        self._state.put_conversation(conversation.model_dump(mode="json"))

    def list(self, owner: Owner, limit: int) -> List[ConversationInfo]:
        return [ConversationInfo(id=doc["id"], title=doc["title"], updated_at=doc["updated_at"],
                                 turns=len(doc.get("turns") or []))
                for doc in self._state.list_conversations(owner[0], owner[1], limit)]

    def purge(self, older_than: datetime) -> int:
        return self._state.purge_conversations(older_than)

    def delete(self, conversation_id: str) -> None:
        self._state.delete_conversation(conversation_id)

    def locked(self, conversation_id: str, ttl_s: int) -> ContextManager[None]:
        return self._state.lock(f"conversation:{conversation_id}", ttl_s)

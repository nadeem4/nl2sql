"""The answer ratings in the state store."""
from __future__ import annotations

from typing import Any, List, Optional


class FeedbackStore:
    def __init__(self, state: Any) -> None:
        self._state = state

    def add(self, row: dict) -> dict:
        return self._state.add_feedback(row)

    def list(self, limit: Optional[int] = None) -> List[dict]:
        return self._state.list_feedback(limit=limit)

    def clear(self) -> int:
        return self._state.clear_feedback()

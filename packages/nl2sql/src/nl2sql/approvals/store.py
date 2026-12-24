"""Approval documents in the state store."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional


class ApprovalStore:
    def __init__(self, state: Any) -> None:
        self._state = state

    def get(self, request_id: str) -> Optional[Dict[str, Any]]:
        return self._state.get_approval(request_id)

    def put(self, doc: Dict[str, Any]) -> None:
        self._state.put_approval(doc)

    def list(self, status: Optional[str]) -> List[Dict[str, Any]]:
        return self._state.list_approvals(status)

    def decide(self, request_id: str, status: str, *, by: Optional[str]) -> Optional[Dict[str, Any]]:
        return self._state.decide_approval(request_id, status, by=by)

    def purge(self, older_than: datetime) -> int:
        return self._state.purge_approvals(older_than)

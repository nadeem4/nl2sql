"""The review queue's proposals in the state store, and the lock an accept holds."""
from __future__ import annotations

from datetime import datetime
from typing import Any, ContextManager, List, Optional

from nl2sql_sdk.stores import Proposal


class ProposalStore:
    def __init__(self, state: Any) -> None:
        self._state = state

    def get(self, proposal_id: str) -> Optional[Proposal]:
        return self._state.get_proposal(proposal_id)

    def put(self, proposal: Proposal) -> None:
        self._state.put_proposal(proposal)

    def list(self, *, kind: Optional[str], status: Optional[str], datasource_id: Optional[str]) -> List[Proposal]:
        return self._state.list_proposals(kind=kind, status=status, datasource_id=datasource_id)

    def decide(self, proposal_id: str, status: str, *, by: Optional[str], reason: Optional[str] = None,
               wrote: Optional[str] = None) -> Optional[Proposal]:
        return self._state.decide_proposal(proposal_id, status, by=by, reason=reason, wrote=wrote)

    def locked(self, name: str, ttl_s: int) -> ContextManager[None]:
        return self._state.lock(name, ttl_s=ttl_s)

    def purge(self, older_than: datetime) -> int:
        return self._state.purge_proposals(older_than)

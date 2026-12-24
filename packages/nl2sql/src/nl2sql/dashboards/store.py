"""Workspaces, dashboards and saved answers in the state store: ownership, and the models behind the JSON documents.

Each is its owner's, a ``(tenant_id, user_id)`` pair as for a conversation: another caller's is "not found", never
"forbidden". An admin reading a saved answer is another caller.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, ContextManager, Iterable, Iterator, List, Optional

from nl2sql.dashboards.models import Dashboard, SavedAnswer, TileRun, Workspace
from nl2sql.errors import AnswerNotFound, DashboardNotFound, WorkspaceNotFound
from nl2sql.ownership import Owner, owned_by, owner_of

_ANSWERS_LOCK_TTL_S = 30


def owner_for(user_context: Any, default_tenant: Optional[str]) -> Owner:
    """The caller's owner pair. A missing caller is a bug in the calling code, never an anonymous owner."""
    if user_context is None:
        raise TypeError("user_context is required")
    return owner_of(user_context, default_tenant)


class DashboardStore:
    """The state store's workspace, dashboard and stored-result documents as models."""

    def __init__(self, state: Any) -> None:
        self._state = state

    # ---- workspaces

    def workspace(self, workspace_id: str, owner: Owner) -> Workspace:
        doc = self._state.get_workspace(workspace_id)
        if doc is None or not owned_by(owner, doc.get("tenant_id"), doc.get("user_id")):
            raise WorkspaceNotFound(f"No workspace '{workspace_id}' for this caller.")
        return Workspace.model_validate(doc)

    def workspaces(self, owner: Owner) -> List[Workspace]:
        return [Workspace.model_validate(doc) for doc in self._state.list_workspaces(*owner)]

    def put_workspace(self, workspace: Workspace) -> None:
        self._state.put_workspace(workspace.model_dump(mode="json"))

    def delete_workspace(self, workspace_id: str) -> None:
        self._state.delete_workspace(workspace_id)

    # ---- dashboards

    def get(self, dashboard_id: str, owner: Owner) -> Dashboard:
        doc = self._state.get_dashboard(dashboard_id)
        if doc is None or not owned_by(owner, doc.get("tenant_id"), doc.get("user_id")):
            raise DashboardNotFound(f"No dashboard '{dashboard_id}' for this caller.")
        return Dashboard.model_validate(doc)

    def list(self, owner: Owner) -> List[Dashboard]:
        """The owner's dashboards of every status, newest first."""
        return [Dashboard.model_validate(doc) for doc in self._state.list_dashboards(*owner)]

    def find(self, dashboard_id: str) -> Optional[Dashboard]:
        """Whoever owns it: the scheduler, which has no caller."""
        doc = self._state.get_dashboard(dashboard_id)
        return Dashboard.model_validate(doc) if doc else None

    def scheduled(self) -> Iterator[Dashboard]:
        """Every owner's dashboards that have a schedule."""
        for doc in self._state.list_scheduled_dashboards():
            yield Dashboard.model_validate(doc)

    def lock(self, dashboard_id: str, ttl_s: int) -> ContextManager[None]:
        """The lease a refresh or an edit holds."""
        return self._state.lock(f"dashboard-refresh:{dashboard_id}", ttl_s)

    def put(self, dashboard: Dashboard) -> None:
        self._state.put_dashboard(dashboard.model_dump(mode="json"))

    def purge(self, older_than: datetime) -> int:
        return self._state.purge_dashboards(older_than)

    def delete(self, dashboard_id: str) -> None:
        self._state.delete_dashboard(dashboard_id)

    # ---- stored results

    def runs(self, dashboard_id: str) -> List[TileRun]:
        return [TileRun.model_validate(doc) for doc in self._state.get_tile_runs(dashboard_id)]

    def put_runs(self, dashboard_id: str, runs: Iterable[TileRun]) -> None:
        """Replace the last result of each chart in ``runs``; the others' are kept."""
        docs = [run.model_dump(mode="json") for run in runs]
        if docs:
            self._state.put_tile_runs(dashboard_id, docs)

    def drop_runs(self, dashboard_id: str, tile_ids: Iterable[str]) -> None:
        tile_ids = list(tile_ids)
        if tile_ids:
            self._state.delete_tile_runs(dashboard_id, tile_ids)

    def last_run(self, dashboard_id: str, tile_id: str) -> Optional[TileRun]:
        """A tile's last stored result, or None when it has none."""
        for run in self.runs(dashboard_id):
            if run.tile_id == tile_id:
                return run
        return None


class AnswerStore:
    def __init__(self, state: Any) -> None:
        self._state = state

    def locked(self, owner: Owner) -> ContextManager[None]:
        """The owner's lease, for a write that reads their answers first."""
        return self._state.lock(f"answers:{owner[0]}:{owner[1]}", ttl_s=_ANSWERS_LOCK_TTL_S)

    def put(self, answer: SavedAnswer) -> None:
        self._state.put_saved_answer(answer.model_dump(mode="json"))

    def get(self, answer_id: str, owner: Owner) -> SavedAnswer:
        doc = self._state.get_saved_answer(answer_id)
        if doc is None or not owned_by(owner, doc.get("tenant_id"), doc.get("user_id")):
            raise AnswerNotFound(f"No saved answer '{answer_id}' for this caller.")
        return SavedAnswer.model_validate(doc)

    def list(self, owner: Owner) -> List[SavedAnswer]:
        return [SavedAnswer.model_validate(d) for d in self._state.list_saved_answers(owner[0], owner[1])]

    def delete(self, answer_id: str, owner: Owner) -> None:
        self.get(answer_id, owner)  # another owner's is not found, and deletes nothing
        self._state.delete_saved_answer(answer_id)

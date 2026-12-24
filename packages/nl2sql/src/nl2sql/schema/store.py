"""Schema snapshots, their versions and the diffs between them, in the state store."""
from __future__ import annotations

from typing import Any, List, Optional, Set

from nl2sql_sdk.schema import SchemaDiff, SchemaSnapshot


class SnapshotStore:
    def __init__(self, state: Any) -> None:
        self._state = state

    def put(self, snapshot: SchemaSnapshot) -> str:
        return self._state.put_snapshot(snapshot)

    def get(self, datasource_id: str, schema_version: str) -> Optional[SchemaSnapshot]:
        return self._state.get_snapshot(datasource_id, schema_version)

    def versions(self, datasource_id: str) -> List[str]:
        return self._state.list_versions(datasource_id)

    def keep(self, datasource_id: str, keep: Set[str]) -> int:
        return self._state.keep_snapshots(datasource_id, keep)

    def put_diff(self, diff: SchemaDiff) -> None:
        self._state.put_schema_diff(diff)

    def get_diff(self, datasource_id: str, schema_version: str) -> Optional[SchemaDiff]:
        return self._state.get_schema_diff(datasource_id, schema_version)

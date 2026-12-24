"""API keys in the state store."""
from __future__ import annotations

from typing import Any, Dict, List, Optional


class ApiKeyStore:
    def __init__(self, state: Any) -> None:
        self._state = state

    def add(self, row: Dict[str, Any]) -> None:
        self._state.add_api_key(row)

    def get(self, key_id: str) -> Optional[Dict[str, Any]]:
        return self._state.get_api_key(key_id)

    def list(self) -> List[Dict[str, Any]]:
        return self._state.list_api_keys()

    def revoke(self, key_id: str, revoked_at: str) -> bool:
        return self._state.revoke_api_key(key_id, revoked_at)

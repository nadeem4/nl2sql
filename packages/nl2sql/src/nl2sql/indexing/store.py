"""The index build lock in the state store."""
from __future__ import annotations

from typing import Any, ContextManager

INDEX_LOCK = "index"
INDEX_LOCK_TTL_S = 3600


def index_lock(state: Any) -> ContextManager[Any]:
    return state.lock(INDEX_LOCK, ttl_s=INDEX_LOCK_TTL_S)

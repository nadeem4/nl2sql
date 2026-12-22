"""Who a stored document belongs to."""
from __future__ import annotations

from typing import Any, Optional, Tuple

Owner = Tuple[Optional[str], Optional[str]]  # (tenant_id, user_id)


def owner_of(user: Any, default_tenant: Optional[str]) -> Owner:
    """The pair a document belongs to: the caller's tenant (else the engine's) and user.

    Raises:
        TypeError: no caller, or a caller with no ``user_id``. Failing open would make a shared anonymous owner.
    """
    user_id = getattr(user, "user_id", None)
    if not user_id:
        raise TypeError("user_context is required: pass the caller (a UserContext with a user_id).")
    return (getattr(user, "tenant_id", None) or default_tenant, user_id)


def owned_by(owner: Owner, tenant_id: Optional[str], user_id: Optional[str]) -> bool:
    return (tenant_id, user_id) == owner

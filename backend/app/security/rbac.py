"""Role-based access control helpers."""

from __future__ import annotations

from app.domain.enums import ROLE_RANK, UserRole
from app.domain.errors import forbidden


def has_role(actual: UserRole, required: UserRole) -> bool:
    return ROLE_RANK[actual] >= ROLE_RANK[required]


def require_role(actual: UserRole, required: UserRole) -> None:
    if not has_role(actual, required):
        raise forbidden(f"Role '{required.value}' or higher is required.")


def has_scope(granted_scopes: list[str] | None, required_scope: str | None) -> bool:
    """Session auth uses ``granted_scopes=None`` (full role access); API tokens check scopes."""
    if granted_scopes is None or required_scope is None:
        return True
    return "*" in granted_scopes or required_scope in granted_scopes

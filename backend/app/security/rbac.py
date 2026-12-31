"""Role-based access control helpers."""

from __future__ import annotations

from app.domain.enums import ROLE_RANK, UserRole
from app.domain.errors import forbidden
from app.services.principal import Principal

# Documented API token scopes (per SECURITY_DESIGN.md:54). These are the only
# scopes that may be stored in a token's ``scopes_json`` field. Any other string
# stored via ``CreateApiTokenRequest.scopes`` will be rejected at creation time.
DOCUMENTED_TOKEN_SCOPES = {
    "agents:read",
    "agents:write",
    "agents:control",
    "runs:execute",
    "approvals:decide",
    "logs:read",
    "logs:control",
    "providers:read",
    "providers:control",
    "settings:read",
    "settings:control",
    "tools:read",
    "tools:control",
    "dev:read",
    "dev:write",
}


def has_role(actual: UserRole, required: UserRole) -> bool:
    return ROLE_RANK[actual] >= ROLE_RANK[required]


def require_role(actual: UserRole, required: UserRole) -> None:
    if not has_role(actual, required):
        raise forbidden(f"Role '{required.value}' or higher is required.")


def has_scope(principal: Principal, required_scope: str | None) -> bool:
    """Session logins keep role-based access; every other caller needs the scope (fail closed)."""
    if required_scope is None:
        return True
    if principal.auth_type == "session":
        return True
    granted = principal.scopes or []
    return "*" in granted or required_scope in granted


def require_scope(principal: Principal, required_scope: str) -> None:
    """Raise ``403 Forbidden`` unless ``principal`` may use ``required_scope``.

    Only ``auth_type == "session"`` principals skip the scope check (they keep
    role-based access). Any other principal, including one with ``scopes=None``,
    must hold the scope explicitly.
    """
    if not has_scope(principal, required_scope):
        raise forbidden(f"API token missing required scope: '{required_scope}'.")

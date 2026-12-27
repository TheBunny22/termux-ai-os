"""Role-based access control helpers."""

from __future__ import annotations

from app.domain.enums import ROLE_RANK, UserRole
from app.domain.errors import forbidden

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


def has_scope(granted_scopes: list[str] | None, required_scope: str | None) -> bool:
    """Session auth uses ``granted_scopes=None`` (full role access); API tokens check scopes."""
    if granted_scopes is None or required_scope is None:
        return True
    return "*" in granted_scopes or required_scope in granted_scopes


def require_scope(granted_scopes: list[str] | None, required_scope: str) -> None:
    """Enforce that ``granted_scopes`` contains ``required_scope``.

    Raises ``403 Forbidden`` if the check fails.  When ``granted_scopes`` is
    ``None`` (session/authenticated-user context) the check passes — session
    users retain role-based access.  API tokens must explicitly include the
    required scope.
    """
    if granted_scopes is None:
        # Session users keep role-based access; do not downgrade to scope-only.
        return
    if "*" in granted_scopes or required_scope in granted_scopes:
        return
    raise forbidden(f"API token missing required scope: '{required_scope}'.")

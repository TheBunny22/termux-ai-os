"""Authenticated caller principal passed through transport -> services."""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.enums import UserRole


@dataclass(frozen=True)
class Principal:
    user_id: str
    username: str
    role: UserRole
    auth_type: str  # "session" | "api_token"
    session_id: str | None = None
    csrf_token_hash: str | None = None
    token_id: str | None = None
    scopes: list[str] | None = None
    ip_address: str | None = None
    request_id: str | None = None

    @property
    def audit_actor_type(self) -> str:
        return "api_token" if self.auth_type == "api_token" else "user"

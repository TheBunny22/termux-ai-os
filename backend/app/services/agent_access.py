"""Who may use the built-in system agent, and which tools are reserved for it."""

from __future__ import annotations

import sqlite3

from app.db.repositories.agents import AgentRepository
from app.domain.enums import UserRole
from app.domain.errors import conflict, not_found
from app.services.principal import Principal

SYSTEM_TOOL_NAMES = frozenset(
    {
        "system.status",
        "system.agents",
        "system.runs",
        "system.providers",
        "system.extensions",
        "system.logs",
        "system.memory",
        "system.docs",
    }
)


def can_use_system_agent(principal: Principal) -> bool:
    """Only a signed-in administrator. API tokens are refused, whatever their role."""
    return principal.role == UserRole.ADMIN and principal.auth_type == "session"


def require_agent(repo: AgentRepository, principal: Principal, agent_id: str) -> sqlite3.Row:
    """Return the agent, or "not found" when it is missing or private to administrators."""
    row = repo.get_agent(agent_id)
    if row is None or (bool(row["is_system"]) and not can_use_system_agent(principal)):
        raise not_found("Agent not found.")
    return row


def require_editable_agent(
    repo: AgentRepository, principal: Principal, agent_id: str
) -> sqlite3.Row:
    """Like ``require_agent``, but the system agent can only be changed on the Control page."""
    row = require_agent(repo, principal, agent_id)
    if bool(row["is_system"]):
        raise conflict("This is the built-in system agent. Manage it on the Control page.")
    return row

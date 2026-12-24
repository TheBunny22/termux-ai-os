"""Schemas for the System Control Center."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.agents import AgentResponse


class ControlSettingsRequest(BaseModel):
    provider_id: str = Field(min_length=1, max_length=64)
    model: str = Field(min_length=1, max_length=160, pattern=r"\S")
    enabled: bool = True


class ControlStatusResponse(BaseModel):
    enabled: bool
    # None until an administrator sets it up.
    agent: AgentResponse | None = None
    provider_name: str | None = None
    # The agent works without its skill, but knows less about the app.
    skill_id: str
    skill_approved: bool


class ControlChange(BaseModel):
    field: str
    before: Any = None
    after: Any = None


class ControlActionResponse(BaseModel):
    """A change the system agent proposed. The values are the ones that are stored and applied."""

    id: str
    tool_name: str
    target_type: str
    target_id: str
    title: str
    # New access first.
    notes: list[str]
    changes: list[ControlChange]
    status: Literal[
        "pending",
        "applying",
        "applied",
        "refused",
        "expired",
        "failed",
        "unknown",
        "undoing",
        "undone",
    ]
    undoable: bool
    error: str | None = None
    created_at: str
    decided_at: str | None = None
    expires_at: str | None = None


class ControlDecisionRequest(BaseModel):
    approve: bool = Field(strict=True)

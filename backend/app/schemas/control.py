"""Schemas for the System Control Center."""

from __future__ import annotations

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

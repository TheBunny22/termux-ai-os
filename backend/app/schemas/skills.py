"""Pydantic schemas for agent skills."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class SkillResponse(BaseModel):
    id: str
    description: str
    source: Literal["bundled", "user"]
    content_hash: str
    enabled: bool
    last_error: str | None = None
    created_at: str
    updated_at: str


class SkillDetailResponse(SkillResponse):
    """Everything an administrator needs to review a skill before approving it."""

    instructions: str
    files: list[str]


class SkillApproveRequest(BaseModel):
    """The reviewed fingerprint, so approval cannot apply to content that changed since."""

    content_hash: str = Field(min_length=64, max_length=64)


class AgentSkillsUpdateRequest(BaseModel):
    skill_ids: list[str] = Field(max_length=20)

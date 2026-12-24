"""Pydantic schemas for agent chats."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ConversationUpdateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    title: str = Field(min_length=1, max_length=80)


class ConversationResponse(BaseModel):
    id: str
    agent_id: str
    title: str
    source: Literal["user", "delegated"]
    summary: str
    created_at: str
    updated_at: str

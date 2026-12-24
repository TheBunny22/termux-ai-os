"""Pydantic schemas for agent chats."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class ConversationResponse(BaseModel):
    id: str
    agent_id: str
    title: str
    source: Literal["user", "delegated"]
    summary: str
    created_at: str
    updated_at: str

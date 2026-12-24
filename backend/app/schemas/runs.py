"""Pydantic schemas for agent runs, streaming messages, and WS tickets."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class WsTicketResponse(BaseModel):
    ticket: str
    expires_in_sec: int


class RunCreateRequest(BaseModel):
    input_text: str = Field(min_length=1, max_length=16000)
    # Omitted: continue the agent's most recent chat.
    conversation_id: str | None = Field(default=None, min_length=1, max_length=64)


class ApprovalResponse(BaseModel):
    """A tool call that waits for a person's answer."""

    id: str
    agent_id: str
    agent_name: str
    run_id: str
    tool_name: str
    risk_level: str
    arguments: dict[str, Any]
    created_at: str
    expires_at: str


class ApprovalDecisionRequest(BaseModel):
    approve: bool


class RunResponse(BaseModel):
    id: str
    agent_id: str
    conversation_id: str | None = None
    status: str
    input_text: str
    output_text: str | None = None
    provider_type: str | None = None
    model: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    latency_ms: int | None = None
    error_code: str | None = None
    error_message: str | None = None
    cancel_requested: bool = False
    created_at: str
    started_at: str | None = None
    completed_at: str | None = None


class AgentMessageResponse(BaseModel):
    id: str
    agent_id: str
    run_id: str | None = None
    conversation_id: str | None = None
    role: str
    content: str
    tool_name: str | None = None
    tool_call_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str

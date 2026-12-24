"""Schemas for tasks an agent does on a schedule, and for files in its workspace."""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, Field, model_validator

ClockTime = Annotated[str, Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")]


class ScheduleRequest(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    prompt: str = Field(min_length=1, max_length=16000)
    every_minutes: int | None = Field(default=None, ge=5, le=10080)
    # Local time of the device, for example "08:30".
    daily_at: ClockTime | None = None
    enabled: bool = True

    @model_validator(mode="after")
    def _exactly_one_rhythm(self) -> ScheduleRequest:
        if (self.every_minutes is None) == (self.daily_at is None):
            raise ValueError("Set either every_minutes or daily_at.")
        return self


class ScheduleResponse(BaseModel):
    id: str
    agent_id: str
    name: str
    prompt: str
    every_minutes: int | None = None
    daily_at: str | None = None
    enabled: bool
    conversation_id: str | None = None
    next_run_at: str | None = None
    last_run_at: str | None = None
    last_run_id: str | None = None
    last_error: str | None = None
    created_at: str


class AgentFileResponse(BaseModel):
    path: str
    size_bytes: int
    modified_at: str

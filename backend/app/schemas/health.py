"""Health-check response schemas (safe non-secret fields only)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class LivenessResponse(BaseModel):
    status: Literal["ok"] = "ok"


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: Literal["termux-ai-os"] = "termux-ai-os"
    environment: str
    timestamp: datetime

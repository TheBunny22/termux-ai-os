"""Unified tool execution contracts shared across builtin, plugin, and MCP tools."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from app.domain.enums import ToolRiskLevel, ToolSourceType
from app.services.principal import Principal


@dataclass(frozen=True)
class ToolExecutionContext:
    agent_id: str
    workspace_dir: Path
    timeout_sec: float
    max_output_bytes: int
    run_id: str | None = None
    # The person behind the call. Set only for the system agent's tools.
    principal: Principal | None = None


class ToolDefinition(BaseModel):
    source_type: ToolSourceType
    source_id: str | None = None
    name: str
    description: str
    input_schema: dict[str, Any] = Field(default_factory=lambda: {"type": "object"})
    permission_scope: str
    risk_level: ToolRiskLevel = ToolRiskLevel.LOW
    timeout_sec: int = 30
    max_output_bytes: int = 65536


class ToolInvocationResult(BaseModel):
    tool_name: str
    status: str  # "ok" | "error" | "timed_out"
    output: str
    truncated: bool = False
    duration_ms: int
    error_code: str | None = None
    error_message: str | None = None


ToolHandler = Callable[[dict[str, Any], ToolExecutionContext], Awaitable[Any]]

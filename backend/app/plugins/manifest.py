"""Strict Pydantic schema for Python plugin manifests and declared capabilities."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.domain.enums import ToolRiskLevel


class PluginToolManifest(BaseModel):
    name: str = Field(min_length=2, max_length=120, pattern=r"^[a-z0-9_.-]+$")
    description: str = Field(min_length=1, max_length=400)
    handler: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z_][a-zA-Z0-9_]*$")
    permission_scope: str = Field(default="plugin:invoke", max_length=100)
    risk_level: ToolRiskLevel = ToolRiskLevel.MEDIUM
    timeout_sec: int = Field(default=30, ge=1, le=120)
    max_output_bytes: int = Field(default=65536, ge=256, le=1_048_576)
    input_schema: dict[str, Any] = Field(default_factory=lambda: {"type": "object"})


class PluginManifest(BaseModel):
    name: str = Field(min_length=2, max_length=80, pattern=r"^[a-z0-9_-]+$")
    version: str = Field(min_length=1, max_length=32)
    description: str = Field(default="", max_length=500)
    entrypoint: str = Field(min_length=1, max_length=200)
    permissions: list[str] = Field(default_factory=list, max_length=32)
    tools: list[PluginToolManifest] = Field(default_factory=list, max_length=32)

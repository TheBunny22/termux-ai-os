"""Pydantic schemas for plugins, MCP servers, and registered tools."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.domain.enums import McpStatus, McpTransport, PluginStatus, ToolRiskLevel, ToolSourceType


class PluginResponse(BaseModel):
    id: str
    name: str
    version: str
    description: str
    entrypoint: str
    integrity_hash: str
    requested_permissions: list[str]
    status: PluginStatus
    enabled: bool
    last_error: str | None = None
    created_at: str
    updated_at: str


class McpServerCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    transport: McpTransport
    endpoint: str = Field(min_length=1, max_length=512)
    args: list[str] = Field(default_factory=list, max_length=32)
    env_keys: list[str] = Field(default_factory=list, max_length=32)
    timeout_sec: int = Field(default=30, ge=1, le=300)


class McpServerUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    endpoint: str | None = Field(default=None, min_length=1, max_length=512)
    args: list[str] | None = Field(default=None, max_length=32)
    env_keys: list[str] | None = Field(default=None, max_length=32)
    timeout_sec: int | None = Field(default=None, ge=1, le=300)


class McpServerResponse(BaseModel):
    id: str
    name: str
    transport: McpTransport
    endpoint: str
    args: list[str]
    env_keys: list[str]
    working_dir: str | None = None
    timeout_sec: int
    enabled: bool
    status: McpStatus
    last_error: str | None = None
    last_synced_at: str | None = None
    created_at: str
    updated_at: str


class RegisteredToolResponse(BaseModel):
    id: str
    source_type: ToolSourceType
    source_id: str | None = None
    name: str
    description: str
    input_schema: dict[str, Any]
    permission_scope: str
    risk_level: ToolRiskLevel
    enabled: bool
    timeout_sec: int
    max_output_bytes: int
    updated_at: str


class PluginRegisterRequest(BaseModel):
    directory: str = Field(min_length=1, max_length=256)


class McpSecretWriteRequest(BaseModel):
    token: str = Field(min_length=1, max_length=2048)


class McpSecretStatusResponse(BaseModel):
    server_id: str
    configured: bool
    hint: str | None = None


class McpSyncResponse(BaseModel):
    server: McpServerResponse
    synced_tools: list[str]


class ToolInvokeRequest(BaseModel):
    tool_name: str = Field(min_length=1, max_length=128)
    arguments: dict[str, Any] = Field(default_factory=dict)
    run_id: str | None = Field(default=None, max_length=128)


class ToolInvocationResponse(BaseModel):
    tool_name: str
    status: str
    output: str
    truncated: bool = False
    duration_ms: int
    error_code: str | None = None
    error_message: str | None = None


class ToolUpdateRequest(BaseModel):
    enabled: bool | None = None
    timeout_sec: int | None = Field(default=None, ge=1, le=300)
    max_output_bytes: int | None = Field(default=None, ge=256, le=1048576)

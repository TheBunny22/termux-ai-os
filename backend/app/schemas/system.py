"""Pydantic schemas for logs, audit trail, system status, and settings."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

from app.domain.enums import AuditOutcome, LogLevel, RestartPolicy


class ReadinessResponse(BaseModel):
    status: str
    database_ok: bool
    migrations_applied: int
    runtime_supervisor_status: str


class LogEntryResponse(BaseModel):
    id: int
    level: LogLevel
    category: str
    agent_id: str | None = None
    run_id: str | None = None
    source: str
    message: str
    payload: dict[str, Any]
    created_at: str


class AuditEntryResponse(BaseModel):
    id: int
    actor_type: str
    actor_id: str | None = None
    action: str
    target_type: str
    target_id: str | None = None
    outcome: AuditOutcome
    request_id: str | None = None
    ip_address: str | None = None
    metadata: dict[str, Any]
    created_at: str


class SystemOverviewResponse(BaseModel):
    agents_total: int
    agents_running: int
    agents_error: int
    providers_total: int
    providers_configured: int
    plugins_total: int
    plugins_enabled: int
    mcp_servers_total: int
    mcp_servers_connected: int
    tools_total: int
    recent_logs: list[LogEntryResponse]


class WorkforceAgentSnapshot(BaseModel):
    agent_id: str
    slug: str
    name: str
    description: str
    lifecycle_state: str
    provider_id: str | None = None
    provider_name: str | None = None
    provider_status: str | None = None
    model: str
    latest_run_id: str | None = None
    latest_run_status: str | None = None
    current_phase: str | None = None
    current_task: str | None = None
    context_window: int
    estimated_input_tokens: int | None = None
    memory_count: int
    tool_count: int
    tools: list[str]
    profile_id: str | None = None


class WorkforceStatsResponse(BaseModel):
    agents_total: int
    agents_active: int
    agents_idle: int
    agents_queued: int
    agents_failed: int
    runs_active: int
    runs_completed: int
    runs_failed: int
    avg_duration_ms: int | None = None
    total_prompt_tokens: int
    total_completion_tokens: int
    total_tokens: int
    tool_calls_total: int
    tool_failures_total: int
    memories_total: int
    tools_registered: int
    tools_enabled: int
    agents: list[WorkforceAgentSnapshot]


class SystemInfoResponse(BaseModel):
    service: str
    environment: str
    platform: str
    python_version: str
    termux_detected: bool
    sqlite_size_bytes: int
    bind_host: str
    bind_port: int
    runtime_execution_implemented: bool


class SystemMetricsResponse(BaseModel):
    sqlite_size_bytes: int
    agents_total: int
    agents_running: int
    active_runs: int
    memory_total_bytes: int | None = None
    memory_used_bytes: int | None = None
    process_rss_bytes: int | None = None
    load_average_1m: float | None = None
    disk_total_bytes: int | None = None
    disk_used_bytes: int | None = None
    collected_at: str


WebSearchProvider = Literal["", "duckduckgo", "tavily", "brave", "searxng"]
WebSearchUrl = Annotated[str, Field(max_length=300, pattern=r"^(https?://[^\s@]+)?$")]
SearchSecretName = Literal["tavily", "brave", "github"]


class SystemSettingsResponse(BaseModel):
    max_running_agents: int = Field(default=4, ge=1, le=20)
    log_retention_days: int = Field(default=14, ge=1, le=365)
    default_restart_policy: RestartPolicy = RestartPolicy.ON_FAILURE
    session_idle_minutes: int = Field(default=120, ge=5, le=1440)
    # Tokens all agents together may use per day. 0 means no limit.
    daily_token_limit: int = Field(default=0, ge=0, le=1_000_000_000)
    # Empty means the value from the server's .env file.
    web_search_provider: WebSearchProvider = ""
    web_search_base_url: WebSearchUrl = ""


class SystemSettingsUpdateRequest(BaseModel):
    max_running_agents: int | None = Field(default=None, ge=1, le=20)
    log_retention_days: int | None = Field(default=None, ge=1, le=365)
    default_restart_policy: RestartPolicy | None = None
    session_idle_minutes: int | None = Field(default=None, ge=5, le=1440)
    daily_token_limit: int | None = Field(default=None, ge=0, le=1_000_000_000)
    web_search_provider: WebSearchProvider | None = None
    web_search_base_url: WebSearchUrl | None = None


class SearchSecretRequest(BaseModel):
    value: str = Field(min_length=8, max_length=500, pattern=r"^[\x21-\x7e]+$")


class SearchSecretResponse(BaseModel):
    """Tells whether a key is saved. The key itself is never returned."""

    name: SearchSecretName
    hint: str | None = None


class BackupResponse(BaseModel):
    filename: str
    size_bytes: int
    integrity_ok: bool
    created_at: str


class BackupRestoreResponse(BaseModel):
    restored_from: str
    safety_backup: str
    integrity_ok: bool
    restored_at: str

"""Pydantic schemas for agents, parameters, permissions, and processes."""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.domain.enums import (
    AgentDesiredState,
    AgentLifecycleState,
    PermissionAction,
    PermissionScopeType,
    RestartPolicy,
)


class AgentParameters(BaseModel):
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    max_tokens: int = Field(default=1024, ge=64, le=128000)
    # Optional extra limit for API clients; saving the agent's loop settings replaces it.
    max_tool_steps: int | None = Field(default=None, ge=1, le=25)


class AgentCreateRequest(BaseModel):
    slug: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    name: str = Field(min_length=2, max_length=100)
    description: str = Field(default="", max_length=500)
    provider_id: str | None = None
    model: str = Field(min_length=1, max_length=160)
    system_prompt: str = Field(default="", max_length=16000)
    # None means the default_restart_policy system setting.
    restart_policy: RestartPolicy | None = None
    max_restarts: int = Field(default=5, ge=0, le=50)
    heartbeat_interval_sec: int = Field(default=10, ge=2, le=120)
    max_concurrent_runs: int = Field(default=1, ge=1, le=10)
    parameters: AgentParameters = Field(default_factory=AgentParameters)


class AgentUpdateRequest(BaseModel):
    slug: str | None = Field(
        default=None, min_length=2, max_length=64, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
    )
    name: str | None = Field(default=None, min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    provider_id: str | None = None
    model: str | None = Field(default=None, min_length=1, max_length=160)
    system_prompt: str | None = Field(default=None, max_length=16000)
    restart_policy: RestartPolicy | None = None
    max_restarts: int | None = Field(default=None, ge=0, le=50)
    heartbeat_interval_sec: int | None = Field(default=None, ge=2, le=120)
    max_concurrent_runs: int | None = Field(default=None, ge=1, le=10)
    parameters: AgentParameters | None = None


class AgentPermissionInput(BaseModel):
    scope_type: PermissionScopeType
    resource_id: str = Field(min_length=1, max_length=200)
    action: PermissionAction = PermissionAction.INVOKE
    allowed: bool = False


class AgentPermissionResponse(BaseModel):
    id: str
    agent_id: str
    scope_type: PermissionScopeType
    resource_id: str
    action: PermissionAction
    allowed: bool
    created_at: str


class AgentProcessResponse(BaseModel):
    id: str
    agent_id: str
    pid: int | None = None
    status: str
    started_at: str
    exited_at: str | None = None
    exit_code: int | None = None
    stop_reason: str | None = None
    restart_attempt: int
    last_heartbeat_at: str | None = None
    rss_bytes: int | None = None
    cpu_percent: float | None = None


class AgentResponse(BaseModel):
    id: str
    slug: str
    name: str
    description: str
    provider_id: str | None = None
    model: str
    system_prompt: str
    lifecycle_state: AgentLifecycleState
    desired_state: AgentDesiredState
    restart_policy: RestartPolicy
    max_restarts: int
    heartbeat_interval_sec: int
    max_concurrent_runs: int
    workspace_dir: str
    parameters: AgentParameters
    last_error: str | None = None
    active_process: AgentProcessResponse | None = None
    created_at: str
    updated_at: str

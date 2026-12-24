"""An agent's whole setup as portable data: templates, copies, exports, and imports."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app.core.intelligence import AgentIntelligenceConfig
from app.domain.enums import RestartPolicy
from app.schemas.agents import SLUG_PATTERN, AgentParameters, AgentResponse

ItemName = Annotated[str, Field(min_length=1, max_length=200)]


class AgentBlueprint(BaseModel):
    """Names instead of ids, so it also works on another installation. Never holds secrets."""

    format: Literal["termux-ai-os/agent"] = "termux-ai-os/agent"
    version: Literal[1] = 1
    name: str = Field(min_length=2, max_length=100)
    description: str = Field(default="", max_length=500)
    provider: str | None = Field(default=None, max_length=120)
    # Empty in templates that leave the choice to the user.
    model: str = Field(default="", max_length=160)
    system_prompt: str = Field(default="", max_length=16000)
    restart_policy: RestartPolicy | None = None
    max_restarts: int = Field(default=5, ge=0, le=50)
    heartbeat_interval_sec: int = Field(default=10, ge=2, le=120)
    max_concurrent_runs: int = Field(default=1, ge=1, le=10)
    parameters: AgentParameters = Field(default_factory=AgentParameters)
    intelligence: AgentIntelligenceConfig = Field(default_factory=AgentIntelligenceConfig)
    # A tool of a plugin or MCP server also connects that plugin or server.
    tools: list[ItemName] = Field(default_factory=list, max_length=200)
    skills: list[ItemName] = Field(default_factory=list, max_length=100)


class AgentImportRequest(BaseModel):
    slug: str = Field(min_length=2, max_length=64, pattern=SLUG_PATTERN)
    # Overrides the provider name in the blueprint.
    provider_id: str | None = None
    blueprint: AgentBlueprint


class AgentImportResponse(BaseModel):
    agent: AgentResponse
    # What the blueprint asks for but this installation does not have.
    warnings: list[str]


class AgentTemplateResponse(BaseModel):
    id: str
    is_builtin: bool
    blueprint: AgentBlueprint


class AgentTemplateCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    blueprint: AgentBlueprint

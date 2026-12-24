"""Typed Agent Intelligence configuration schemas and safe server-enforced bounds."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

MemoryTypeName = Literal["working", "short_term", "long_term", "episodic", "semantic"]
PlanStepStatus = Literal["pending", "in_progress", "completed", "failed", "blocked"]


def _default_memory_types() -> list[MemoryTypeName]:
    return ["working", "short_term", "long_term", "episodic"]


class MemoryConfig(BaseModel):
    enabled: bool = True
    types: list[MemoryTypeName] = Field(default_factory=_default_memory_types)
    max_entries: int = Field(default=300, ge=10, le=5000)
    retrieval_limit: int = Field(default=6, ge=0, le=25)
    importance_threshold: float = Field(default=0.25, ge=0.0, le=1.0)
    auto_extract: bool = True
    retention_days: int = Field(default=60, ge=1, le=365)
    # Empty means keyword search only. When set, memory text is sent to the agent's provider.
    embedding_model: str = Field(default="", max_length=160)
    # Typical scores differ between embedding models; 0.3 suits OpenAI text-embedding-3.
    embedding_min_similarity: float = Field(default=0.3, ge=0.0, le=1.0)


class ContextConfig(BaseModel):
    context_window: int = Field(default=32000, ge=2048, le=2000000)
    max_output_tokens: int = Field(default=2048, ge=64, le=128000)
    # Room a long chat must leave for tool results.
    tool_reserve: int = Field(default=2000, ge=0, le=64000)
    memory_reserve: int = Field(default=2500, ge=0, le=64000)
    history_budget: int = Field(default=8000, ge=0, le=256000)
    safety_margin: int = Field(default=1500, ge=128, le=32000)
    auto_compact: bool = True
    # Model that writes chat summaries, on the agent's provider. Empty means the agent's model.
    summary_model: str = Field(default="", max_length=160)


class LoopConfig(BaseModel):
    max_iterations: int = Field(default=6, ge=1, le=25)
    max_tool_calls: int = Field(default=6, ge=0, le=30)
    max_repeated_calls: int = Field(default=2, ge=1, le=10)
    max_consecutive_failures: int = Field(default=2, ge=1, le=10)
    max_retries: int = Field(default=1, ge=0, le=5)
    no_progress_threshold: int = Field(default=2, ge=1, le=10)
    timeout_sec: float = Field(default=120.0, ge=5.0, le=1800.0)
    parallel_tools: bool = False
    # Ask a person before running tools of this risk level or higher.
    ask_before: Literal["never", "high", "medium", "all"] = "never"
    # 0 means no limit.
    max_tokens_per_run: int = Field(default=0, ge=0, le=100_000_000)
    max_tokens_per_day: int = Field(default=0, ge=0, le=100_000_000)


class PlanningConfig(BaseModel):
    enabled: bool = True
    max_steps: int = Field(default=6, ge=1, le=15)


class AgentIntelligenceConfig(BaseModel):
    memory: MemoryConfig = Field(default_factory=MemoryConfig)
    context: ContextConfig = Field(default_factory=ContextConfig)
    loop: LoopConfig = Field(default_factory=LoopConfig)
    planning: PlanningConfig = Field(default_factory=PlanningConfig)


class AgentIntelligenceResponse(BaseModel):
    agent_id: str
    profile_id: str | None = None
    config: AgentIntelligenceConfig
    updated_at: str | None = None


class AgentIntelligenceUpdateRequest(BaseModel):
    profile_id: str | None = None
    config: AgentIntelligenceConfig | None = None


class ExecutionProfileResponse(BaseModel):
    id: str
    name: str
    description: str
    is_builtin: bool
    config: AgentIntelligenceConfig
    created_at: str
    updated_at: str


class ExecutionProfileCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    description: str = Field(default="", max_length=300)
    config: AgentIntelligenceConfig = Field(default_factory=AgentIntelligenceConfig)


class MemoryCreateRequest(BaseModel):
    memory_type: MemoryTypeName = "long_term"
    content: str = Field(min_length=1, max_length=8000)
    summary: str | None = Field(default=None, max_length=1000)
    source_ref: str | None = Field(default=None, max_length=200)
    importance: float = Field(default=0.6, ge=0.0, le=1.0)
    run_id: str | None = None
    metadata: dict[str, object] = Field(default_factory=dict)
    retention_days: int | None = Field(default=None, ge=1, le=365)


class MemoryUpdateRequest(BaseModel):
    content: str | None = Field(default=None, min_length=1, max_length=8000)
    summary: str | None = Field(default=None, max_length=1000)
    importance: float | None = Field(default=None, ge=0.0, le=1.0)
    metadata: dict[str, object] | None = None


class MemoryEntryResponse(BaseModel):
    id: str
    agent_id: str
    run_id: str | None = None
    user_id: str | None = None
    memory_type: MemoryTypeName
    content: str
    summary: str | None = None
    source_ref: str | None = None
    metadata: dict[str, object]
    importance: float
    version: int
    access_count: int
    expires_at: str | None = None
    created_at: str
    updated_at: str
    score: float | None = None


class MemorySearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    memory_types: list[MemoryTypeName] | None = None
    limit: int = Field(default=8, ge=1, le=50)
    importance_threshold: float = Field(default=0.0, ge=0.0, le=1.0)


class MemorySummaryResponse(BaseModel):
    agent_id: str
    total_entries: int
    by_type: dict[str, int]
    summary_text: str


class PlanStepSchema(BaseModel):
    id: str
    title: str
    status: PlanStepStatus = "pending"
    note: str | None = None


class ExecutionStateResponse(BaseModel):
    run_id: str
    agent_id: str
    current_phase: str
    current_task: str
    plan: list[PlanStepSchema]
    completed_steps: list[str]
    pending_steps: list[str]
    memory_refs: list[str]
    saved_memory_refs: list[str]
    context_summary: str | None = None
    context_metrics: dict[str, object]
    iteration_count: int
    tool_call_count: int
    retry_count: int
    no_progress_count: int
    resumable: bool
    last_successful_op: str | None = None
    completion_reason: str | None = None
    error_info: str | None = None
    created_at: str
    updated_at: str

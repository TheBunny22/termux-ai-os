"""REST endpoints for Agent Core profiles, intelligence config, memory, and run state."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from app.api.dependencies import (
    get_agent_core_service,
    get_run_service,
    require_principal,
    require_scope,
)
from app.core.intelligence import (
    AgentIntelligenceResponse,
    AgentIntelligenceUpdateRequest,
    ExecutionProfileCreateRequest,
    ExecutionProfileResponse,
    ExecutionStateResponse,
    MemoryCreateRequest,
    MemoryEntryResponse,
    MemorySearchRequest,
    MemorySummaryResponse,
    MemoryUpdateRequest,
)
from app.schemas.runs import RunResponse
from app.services.principal import Principal

profiles_router = APIRouter(prefix="/execution-profiles", tags=["agent-core"])
router = APIRouter(prefix="/agents", tags=["agent-core"])


@profiles_router.get("", response_model=list[ExecutionProfileResponse])
async def list_profiles(
    request: Request,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:read")),
) -> list[ExecutionProfileResponse]:
    return get_agent_core_service(request).list_profiles(principal)


@profiles_router.post("", response_model=ExecutionProfileResponse, status_code=201)
async def create_profile(
    request: Request,
    payload: ExecutionProfileCreateRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:write")),
) -> ExecutionProfileResponse:
    return get_agent_core_service(request).create_profile(principal, payload)


@profiles_router.delete("/{profile_id}", status_code=204)
async def delete_profile(
    request: Request,
    profile_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:write")),
) -> None:
    get_agent_core_service(request).delete_profile(principal, profile_id)


@router.get("/{agent_id}/intelligence", response_model=AgentIntelligenceResponse)
async def get_intelligence(
    request: Request,
    agent_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:read")),
) -> AgentIntelligenceResponse:
    return get_agent_core_service(request).get_intelligence(principal, agent_id)


@router.put("/{agent_id}/intelligence", response_model=AgentIntelligenceResponse)
async def update_intelligence(
    request: Request,
    agent_id: str,
    payload: AgentIntelligenceUpdateRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:write")),
) -> AgentIntelligenceResponse:
    return get_agent_core_service(request).update_intelligence(principal, agent_id, payload)


@router.get("/{agent_id}/memory", response_model=list[MemoryEntryResponse])
async def list_memories(
    request: Request,
    agent_id: str,
    memory_type: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:read")),
) -> list[MemoryEntryResponse]:
    return get_agent_core_service(request).list_memories(
        principal, agent_id, memory_type=memory_type, limit=limit
    )


@router.post("/{agent_id}/memory", response_model=MemoryEntryResponse, status_code=201)
async def store_memory(
    request: Request,
    agent_id: str,
    payload: MemoryCreateRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:write")),
) -> MemoryEntryResponse:
    return get_agent_core_service(request).store_memory(principal, agent_id, payload)


@router.post("/{agent_id}/memory/search", response_model=list[MemoryEntryResponse])
async def search_memories(
    request: Request,
    agent_id: str,
    payload: MemorySearchRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:read")),
) -> list[MemoryEntryResponse]:
    return await get_agent_core_service(request).search_memories(principal, agent_id, payload)


@router.get("/{agent_id}/memory/summary", response_model=MemorySummaryResponse)
async def summarize_memories(
    request: Request,
    agent_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:read")),
) -> MemorySummaryResponse:
    return get_agent_core_service(request).summarize_memories(principal, agent_id)


@router.patch("/{agent_id}/memory/{memory_id}", response_model=MemoryEntryResponse)
async def update_memory(
    request: Request,
    agent_id: str,
    memory_id: str,
    payload: MemoryUpdateRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:write")),
) -> MemoryEntryResponse:
    return get_agent_core_service(request).update_memory(principal, agent_id, memory_id, payload)


@router.delete("/{agent_id}/memory/{memory_id}", status_code=204)
async def delete_memory(
    request: Request,
    agent_id: str,
    memory_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:write")),
) -> None:
    get_agent_core_service(request).delete_memory(principal, agent_id, memory_id)


@router.delete("/{agent_id}/memory")
async def clear_memories(
    request: Request,
    agent_id: str,
    memory_type: str | None = Query(default=None),
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:write")),
) -> dict[str, int]:
    return get_agent_core_service(request).clear_memories(
        principal, agent_id, memory_type=memory_type
    )


@router.get("/{agent_id}/runs/{run_id}/state", response_model=ExecutionStateResponse)
async def get_execution_state(
    request: Request,
    agent_id: str,
    run_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:read")),
) -> ExecutionStateResponse:
    return get_agent_core_service(request).get_execution_state(principal, agent_id, run_id)


@router.post("/{agent_id}/runs/{run_id}/recover", response_model=RunResponse, status_code=202)
async def recover_run(
    request: Request,
    agent_id: str,
    run_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("runs:execute")),
) -> RunResponse:
    # Safe recovery only re-runs failed/interrupted runs using existing retry safeguards.
    return get_run_service(request).retry_run(principal, agent_id, run_id)

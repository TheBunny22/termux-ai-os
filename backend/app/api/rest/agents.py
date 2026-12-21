"""Agent CRUD, permissions, and safe lifecycle REST routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, Response

from app.api.dependencies import (
    get_agent_service,
    get_extension_service,
    get_system_service,
    require_principal,
    require_scope,
)
from app.schemas.agents import (
    AgentCreateRequest,
    AgentPermissionInput,
    AgentPermissionResponse,
    AgentProcessResponse,
    AgentResponse,
    AgentUpdateRequest,
)
from app.schemas.extensions import ToolInvocationResponse, ToolInvokeRequest
from app.schemas.system import LogEntryResponse
from app.services.principal import Principal

router = APIRouter(prefix="/agents", tags=["agents"])


@router.get("", response_model=list[AgentResponse])
async def list_agents(
    request: Request,
    state: str | None = None,
    provider_id: str | None = None,
    q: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:read")),
) -> list[AgentResponse]:
    return get_agent_service(request).list_agents(
        principal,
        state=state,
        provider_id=provider_id,
        query=q,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=AgentResponse, status_code=201)
async def create_agent(
    request: Request,
    payload: AgentCreateRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:control")),
) -> AgentResponse:
    return get_agent_service(request).create_agent(principal, payload)


@router.get("/{agent_id}", response_model=AgentResponse)
async def get_agent(
    request: Request,
    agent_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:read")),
) -> AgentResponse:
    return get_agent_service(request).get_agent(principal, agent_id)


@router.patch("/{agent_id}", response_model=AgentResponse)
async def update_agent(
    request: Request,
    agent_id: str,
    payload: AgentUpdateRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:control")),
) -> AgentResponse:
    return get_agent_service(request).update_agent(principal, agent_id, payload)


@router.delete("/{agent_id}", status_code=204)
async def delete_agent(
    request: Request,
    agent_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:control")),
) -> Response:
    get_agent_service(request).delete_agent(principal, agent_id)
    return Response(status_code=204)


@router.post("/{agent_id}/disable", response_model=AgentResponse)
async def disable_agent(
    request: Request,
    agent_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:control")),
) -> AgentResponse:
    return await get_agent_service(request).disable_agent(principal, agent_id)


@router.post("/{agent_id}/enable", response_model=AgentResponse)
async def enable_agent(
    request: Request,
    agent_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:control")),
) -> AgentResponse:
    return get_agent_service(request).enable_agent(principal, agent_id)


@router.post("/{agent_id}/start", response_model=AgentResponse)
async def start_agent(
    request: Request,
    agent_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:control")),
) -> AgentResponse:
    return await get_agent_service(request).start_agent(principal, agent_id)


@router.post("/{agent_id}/stop", response_model=AgentResponse)
async def stop_agent(
    request: Request,
    agent_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:control")),
) -> AgentResponse:
    return await get_agent_service(request).stop_agent(principal, agent_id)


@router.post("/{agent_id}/restart", response_model=AgentResponse)
async def restart_agent(
    request: Request,
    agent_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:control")),
) -> AgentResponse:
    return await get_agent_service(request).restart_agent(principal, agent_id)


@router.get("/{agent_id}/permissions", response_model=list[AgentPermissionResponse])
async def list_permissions(
    request: Request,
    agent_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:read")),
) -> list[AgentPermissionResponse]:
    return get_agent_service(request).list_permissions(principal, agent_id)


@router.put("/{agent_id}/permissions", response_model=list[AgentPermissionResponse])
async def replace_permissions(
    request: Request,
    agent_id: str,
    payload: list[AgentPermissionInput],
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:control")),
) -> list[AgentPermissionResponse]:
    return get_agent_service(request).replace_permissions(principal, agent_id, payload)


@router.get("/{agent_id}/processes", response_model=list[AgentProcessResponse])
async def list_processes(
    request: Request,
    agent_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:read")),
) -> list[AgentProcessResponse]:
    return get_agent_service(request).list_processes(principal, agent_id)


@router.get("/{agent_id}/logs", response_model=list[LogEntryResponse])
async def list_agent_logs(
    request: Request,
    agent_id: str,
    run_id: str | None = None,
    category: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("logs:read")),
) -> list[LogEntryResponse]:
    get_agent_service(request).get_agent(principal, agent_id)
    return get_system_service(request).query_logs(
        principal,
        agent_id=agent_id,
        run_id=run_id,
        category=category,
        limit=limit,
    )


@router.post("/{agent_id}/tools/invoke", response_model=ToolInvocationResponse)
async def invoke_agent_tool(
    request: Request,
    agent_id: str,
    payload: ToolInvokeRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:control")),
) -> ToolInvocationResponse:
    return await get_extension_service(request).invoke_agent_tool(principal, agent_id, payload)

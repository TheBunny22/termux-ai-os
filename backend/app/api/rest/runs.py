"""Agent execution runs and conversation history REST routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from app.api.dependencies import get_run_service, require_principal, require_scope
from app.schemas.runs import AgentMessageResponse, RunCreateRequest, RunResponse
from app.services.principal import Principal

router = APIRouter(prefix="/agents", tags=["runs"])


@router.post("/{agent_id}/runs", response_model=RunResponse, status_code=202)
async def create_run(
    request: Request,
    agent_id: str,
    payload: RunCreateRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("runs:execute")),
) -> RunResponse:
    return get_run_service(request).create_run(principal, agent_id, payload)


@router.get("/{agent_id}/runs", response_model=list[RunResponse])
async def list_runs(
    request: Request,
    agent_id: str,
    conversation_id: str | None = Query(default=None, min_length=1, max_length=64),
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:read")),
) -> list[RunResponse]:
    return get_run_service(request).list_runs(principal, agent_id, conversation_id)


@router.get("/{agent_id}/runs/{run_id}", response_model=RunResponse)
async def get_run(
    request: Request,
    agent_id: str,
    run_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:read")),
) -> RunResponse:
    return get_run_service(request).get_run(principal, agent_id, run_id)


@router.post("/{agent_id}/runs/{run_id}/cancel", response_model=RunResponse)
async def cancel_run(
    request: Request,
    agent_id: str,
    run_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("runs:execute")),
) -> RunResponse:
    return get_run_service(request).cancel_run(principal, agent_id, run_id)


@router.post("/{agent_id}/runs/{run_id}/retry", response_model=RunResponse, status_code=202)
async def retry_run(
    request: Request,
    agent_id: str,
    run_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("runs:execute")),
) -> RunResponse:
    return get_run_service(request).retry_run(principal, agent_id, run_id)


@router.get("/{agent_id}/messages", response_model=list[AgentMessageResponse])
async def list_messages(
    request: Request,
    agent_id: str,
    conversation_id: str | None = Query(default=None, min_length=1, max_length=64),
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:read")),
) -> list[AgentMessageResponse]:
    return get_run_service(request).list_messages(principal, agent_id, conversation_id)

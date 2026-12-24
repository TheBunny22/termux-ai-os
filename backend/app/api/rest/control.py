"""REST endpoints of the System Control Center."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.api.dependencies import (
    get_system_action_service,
    get_system_agent_service,
    require_principal,
)
from app.schemas.control import (
    ControlActionResponse,
    ControlDecisionRequest,
    ControlSettingsRequest,
    ControlStatusResponse,
)
from app.services.principal import Principal

router = APIRouter(prefix="/control", tags=["control"])


@router.get("", response_model=ControlStatusResponse)
async def get_control(
    request: Request, principal: Principal = Depends(require_principal)
) -> ControlStatusResponse:
    return get_system_agent_service(request).get_status(principal)


@router.put("", response_model=ControlStatusResponse)
async def configure_control(
    request: Request,
    payload: ControlSettingsRequest,
    principal: Principal = Depends(require_principal),
) -> ControlStatusResponse:
    return await get_system_agent_service(request).configure(principal, payload)


@router.get("/actions", response_model=list[ControlActionResponse])
async def list_actions(
    request: Request, principal: Principal = Depends(require_principal)
) -> list[ControlActionResponse]:
    return get_system_action_service(request).list_actions(principal)


@router.post("/actions/{action_id}", response_model=ControlActionResponse)
async def decide_action(
    request: Request,
    action_id: str,
    payload: ControlDecisionRequest,
    principal: Principal = Depends(require_principal),
) -> ControlActionResponse:
    """Approve or refuse. The answer's status says whether an approved change was applied."""
    return await get_system_action_service(request).decide(principal, action_id, payload.approve)


@router.post("/actions/{action_id}/undo", response_model=ControlActionResponse)
async def undo_action(
    request: Request, action_id: str, principal: Principal = Depends(require_principal)
) -> ControlActionResponse:
    return await get_system_action_service(request).undo(principal, action_id)

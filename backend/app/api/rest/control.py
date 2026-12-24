"""REST endpoints of the System Control Center."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.api.dependencies import get_system_agent_service, require_principal
from app.schemas.control import ControlSettingsRequest, ControlStatusResponse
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

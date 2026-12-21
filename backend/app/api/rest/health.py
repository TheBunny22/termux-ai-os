"""Health-check REST routes (liveness public minimal; readiness authenticated)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.api.dependencies import get_system_service, require_principal
from app.schemas.health import HealthResponse, LivenessResponse
from app.schemas.system import ReadinessResponse
from app.services.health_service import HealthService
from app.services.principal import Principal

router = APIRouter(prefix="/health", tags=["health"])


def _get_health_service(request: Request) -> HealthService:
    service: HealthService = request.app.state.health_service
    return service


@router.get("", response_model=HealthResponse)
async def get_health(request: Request) -> HealthResponse:
    return _get_health_service(request).get_health()


@router.get("/live", response_model=LivenessResponse)
async def get_liveness(request: Request) -> LivenessResponse:
    return _get_health_service(request).get_liveness()


@router.get("/ready", response_model=ReadinessResponse)
async def get_readiness(
    request: Request,
    principal: Principal = Depends(require_principal),
) -> ReadinessResponse:
    return get_system_service(request).get_readiness(principal)

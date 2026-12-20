"""Health-check REST routes (thin adapter over HealthService)."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.schemas.health import HealthResponse, LivenessResponse
from app.services.health_service import HealthService

router = APIRouter(prefix="/health", tags=["health"])


def _get_health_service(request: Request) -> HealthService:
    service: HealthService = request.app.state.health_service
    return service


@router.get("", response_model=HealthResponse)
async def get_health(request: Request) -> HealthResponse:
    """Return safe minimal control-plane health status."""
    return _get_health_service(request).get_health()


@router.get("/live", response_model=LivenessResponse)
async def get_liveness(request: Request) -> LivenessResponse:
    """Return minimal liveness probe matching docs/API_SPECIFICATION.md."""
    return _get_health_service(request).get_liveness()

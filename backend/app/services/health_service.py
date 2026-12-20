"""Control-plane health service."""

from __future__ import annotations

from datetime import UTC, datetime

from app.config import Settings
from app.schemas.health import HealthResponse, LivenessResponse


class HealthService:
    """Produces safe, non-secret control-plane health payloads."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def get_liveness(self) -> LivenessResponse:
        return LivenessResponse()

    def get_health(self) -> HealthResponse:
        return HealthResponse(
            environment=self._settings.env,
            timestamp=datetime.now(UTC),
        )

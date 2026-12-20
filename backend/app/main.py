"""FastAPI application factory for Termux AI OS."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response

from app.api.error_handlers import register_error_handlers
from app.api.middleware import RequestContextMiddleware
from app.api.rest.health import router as health_router
from app.config import Settings, get_settings
from app.security.path_guard import resolve_within_root
from app.services.health_service import HealthService

logger = logging.getLogger(__name__)


def _mount_frontend(app: FastAPI, dist_dir: Path) -> None:
    """Serve compiled frontend/dist safely without masking /api/* 404s."""
    index_file = dist_dir / "index.html"
    if not index_file.is_file():
        return

    @app.get("/", include_in_schema=False)
    async def serve_root() -> Response:
        return FileResponse(index_file)

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str) -> Response:
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API endpoint not found.")

        resolved = resolve_within_root(dist_dir, full_path)
        if resolved is not None and resolved.is_file():
            return FileResponse(resolved)

        return FileResponse(index_file)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create a configured FastAPI control-plane instance."""
    resolved_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if not resolved_settings.is_loopback:
            logger.warning(
                "Server configured for non-loopback host '%s'. "
                "Use TLS/VPN and ensure authentication is enabled before exposing.",
                resolved_settings.host,
            )
        yield

    application = FastAPI(
        title="Termux AI OS Control Plane",
        version="0.1.0",
        docs_url="/api/docs" if resolved_settings.env != "production" else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if resolved_settings.env != "production" else None,
        lifespan=lifespan,
    )

    application.state.settings = resolved_settings
    application.state.health_service = HealthService(resolved_settings)

    application.add_middleware(RequestContextMiddleware)

    if resolved_settings.env == "development" and resolved_settings.cors_origin_list:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=resolved_settings.cors_origin_list,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Content-Type", "X-CSRF-Token", "X-Request-Id", "Authorization"],
        )

    register_error_handlers(application)
    application.include_router(health_router, prefix="/api/v1")

    if resolved_settings.serve_frontend:
        _mount_frontend(application, resolved_settings.resolved_frontend_dist_dir)

    return application


app = create_app()

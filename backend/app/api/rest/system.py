"""System status, logs, audit trail, settings, and online SQLite backup REST routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, Response

from app.api.dependencies import (
    get_search_settings,
    get_system_service,
    require_principal,
    require_scope,
)
from app.schemas.system import (
    AuditEntryResponse,
    BackupResponse,
    BackupRestoreResponse,
    LogEntryResponse,
    SearchSecretName,
    SearchSecretRequest,
    SearchSecretResponse,
    SystemInfoResponse,
    SystemMetricsResponse,
    SystemOverviewResponse,
    SystemSettingsResponse,
    SystemSettingsUpdateRequest,
    WorkforceStatsResponse,
)
from app.services.principal import Principal

router = APIRouter(tags=["system"])


@router.get("/logs", response_model=list[LogEntryResponse])
async def query_logs(
    request: Request,
    level: str | None = None,
    category: str | None = None,
    agent_id: str | None = None,
    q: str | None = None,
    before_id: int | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("logs:read")),
) -> list[LogEntryResponse]:
    return get_system_service(request).query_logs(
        principal,
        level=level,
        category=category,
        agent_id=agent_id,
        query=q,
        before_id=before_id,
        limit=limit,
    )


@router.get("/audit", response_model=list[AuditEntryResponse])
async def query_audit(
    request: Request,
    action: str | None = None,
    before_id: int | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("settings:control")),
) -> list[AuditEntryResponse]:
    return get_system_service(request).query_audit(
        principal,
        action=action,
        before_id=before_id,
        limit=limit,
    )


@router.get("/system/overview", response_model=SystemOverviewResponse)
async def get_system_overview(
    request: Request,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("settings:read")),
) -> SystemOverviewResponse:
    return get_system_service(request).get_overview(principal)


@router.get("/system/workforce-stats", response_model=WorkforceStatsResponse)
async def get_workforce_stats(
    request: Request,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("settings:read")),
) -> WorkforceStatsResponse:
    return get_system_service(request).get_workforce_stats(principal)


@router.get("/system/info", response_model=SystemInfoResponse)
async def get_system_info(
    request: Request,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("settings:read")),
) -> SystemInfoResponse:
    return get_system_service(request).get_info(principal)


@router.get("/system/metrics", response_model=SystemMetricsResponse)
async def get_system_metrics(
    request: Request,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("settings:read")),
) -> SystemMetricsResponse:
    return get_system_service(request).get_metrics(principal)


@router.get("/settings", response_model=SystemSettingsResponse)
async def get_settings(
    request: Request,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("settings:read")),
) -> SystemSettingsResponse:
    return get_system_service(request).get_settings(principal)


@router.patch("/settings", response_model=SystemSettingsResponse)
async def update_settings(
    request: Request,
    payload: SystemSettingsUpdateRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("settings:control")),
) -> SystemSettingsResponse:
    return get_system_service(request).update_settings(principal, payload)


@router.get("/settings/secrets", response_model=list[SearchSecretResponse])
async def list_search_secrets(
    request: Request,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("settings:read")),
) -> list[SearchSecretResponse]:
    return get_search_settings(request).list_secrets(principal)


@router.put("/settings/secrets/{name}", response_model=SearchSecretResponse)
async def save_search_secret(
    request: Request,
    name: SearchSecretName,
    payload: SearchSecretRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("settings:control")),
) -> SearchSecretResponse:
    return get_search_settings(request).save_secret(principal, name, payload.value)


@router.delete("/settings/secrets/{name}", status_code=204)
async def delete_search_secret(
    request: Request,
    name: SearchSecretName,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("settings:control")),
) -> Response:
    get_search_settings(request).delete_secret(principal, name)
    return Response(status_code=204)


@router.get("/system/backups", response_model=list[BackupResponse])
async def list_backups(
    request: Request,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("settings:read")),
) -> list[BackupResponse]:
    return get_system_service(request).list_backups(principal)


@router.post("/system/backups", response_model=BackupResponse, status_code=201)
async def create_backup(
    request: Request,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("settings:control")),
) -> BackupResponse:
    return get_system_service(request).create_backup(principal)


@router.post("/system/backups/{filename}/restore", response_model=BackupRestoreResponse)
async def restore_backup(
    request: Request,
    filename: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("settings:control")),
) -> BackupRestoreResponse:
    return get_system_service(request).restore_backup(principal, filename)

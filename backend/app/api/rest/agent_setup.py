"""Templates, export and import, workspace files, and schedules of agents."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import FileResponse

from app.api.dependencies import (
    get_agent_file_service,
    get_blueprint_service,
    get_schedule_service,
    require_principal,
    require_scope,
)
from app.schemas.blueprints import (
    AgentBlueprint,
    AgentImportRequest,
    AgentImportResponse,
    AgentTemplateCreateRequest,
    AgentTemplateResponse,
)
from app.schemas.schedules import AgentFileResponse, ScheduleRequest, ScheduleResponse
from app.services.principal import Principal

router = APIRouter(prefix="/agents", tags=["agents"])
templates_router = APIRouter(prefix="/agent-templates", tags=["agents"])


@templates_router.get("", response_model=list[AgentTemplateResponse])
async def list_templates(
    request: Request,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:read")),
) -> list[AgentTemplateResponse]:
    return get_blueprint_service(request).list_templates(principal)


@templates_router.post("", response_model=AgentTemplateResponse, status_code=201)
async def create_template(
    request: Request,
    payload: AgentTemplateCreateRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:control")),
) -> AgentTemplateResponse:
    return get_blueprint_service(request).create_template(principal, payload)


@templates_router.delete("/{template_id}", status_code=204)
async def delete_template(
    request: Request,
    template_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:control")),
) -> Response:
    get_blueprint_service(request).delete_template(principal, template_id)
    return Response(status_code=204)


@router.post("/import", response_model=AgentImportResponse, status_code=201)
async def import_agent(
    request: Request,
    payload: AgentImportRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:control")),
) -> AgentImportResponse:
    return get_blueprint_service(request).import_agent(principal, payload)


@router.get("/{agent_id}/export", response_model=AgentBlueprint)
async def export_agent(
    request: Request,
    agent_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:read")),
) -> AgentBlueprint:
    return get_blueprint_service(request).export_agent(principal, agent_id)


# ── Files ───────────────────────────────────────────────────────────────────
@router.get("/videos/stream")
async def stream_studio_video(
    request: Request,
    path: str = Query(min_length=1, max_length=240),
    download: bool = Query(default=False),
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:read")),
) -> FileResponse:
    """Resolve a bare video filename across video studio agent workspaces and stream/download it."""
    from fastapi import HTTPException

    file_svc = get_agent_file_service(request)
    suffix = path.rsplit(".", 1)[-1].lower() if "." in path else ""
    video_mime = _INLINE_VIDEO_TYPES.get(f".{suffix}")
    if video_mime is None or ".." in path or path.startswith("/"):
        raise HTTPException(status_code=400, detail="Invalid video filename.")
    rows = request.app.state.db.fetch_all(
        "SELECT id FROM agents WHERE slug LIKE 'vs-%' OR slug = 'video-creator' "
        "ORDER BY updated_at DESC;"
    )
    for row in rows:
        try:
            target = file_svc.path_for_download(principal, str(row["id"]), path)
        except Exception:
            continue
        disp = "attachment" if download else "inline"
        return FileResponse(
            target,
            media_type="application/octet-stream" if download else video_mime,
            headers={"Content-Disposition": f'{disp}; filename="{target.name}"'},
        )
    raise HTTPException(status_code=404, detail="Video file not found in studio workspaces.")


@router.get("/{agent_id}/files", response_model=list[AgentFileResponse])
async def list_files(
    request: Request,
    agent_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:read")),
) -> list[AgentFileResponse]:
    return get_agent_file_service(request).list_files(principal, agent_id)


_INLINE_VIDEO_TYPES: dict[str, str] = {
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
}


@router.get("/{agent_id}/files/content")
async def download_file(
    request: Request,
    agent_id: str,
    path: str = Query(min_length=1, max_length=400),
    inline: bool = Query(default=False),
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:read")),
) -> FileResponse:
    target = get_agent_file_service(request).path_for_download(principal, agent_id, path)
    video_mime = _INLINE_VIDEO_TYPES.get(target.suffix.lower())
    if inline and video_mime is not None:
        return FileResponse(
            target,
            media_type=video_mime,
            headers={"Content-Disposition": f'inline; filename="{target.name}"'},
        )
    # Always a download: a page written by an agent must never open inside the dashboard.
    return FileResponse(target, media_type="application/octet-stream", filename=target.name)


@router.put("/{agent_id}/files/content", response_model=AgentFileResponse)
async def upload_file(
    request: Request,
    agent_id: str,
    path: str = Query(min_length=1, max_length=400),
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:control")),
) -> AgentFileResponse:
    """The request body is the file itself."""
    return await get_agent_file_service(request).save(principal, agent_id, path, request.stream())


@router.delete("/{agent_id}/files/content", status_code=204)
async def delete_file(
    request: Request,
    agent_id: str,
    path: str = Query(min_length=1, max_length=400),
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:control")),
) -> Response:
    get_agent_file_service(request).delete(principal, agent_id, path)
    return Response(status_code=204)


# ── Schedules ───────────────────────────────────────────────────────────────
@router.get("/{agent_id}/schedules", response_model=list[ScheduleResponse])
async def list_schedules(
    request: Request,
    agent_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:read")),
) -> list[ScheduleResponse]:
    return get_schedule_service(request).list_schedules(principal, agent_id)


@router.post("/{agent_id}/schedules", response_model=ScheduleResponse, status_code=201)
async def create_schedule(
    request: Request,
    agent_id: str,
    payload: ScheduleRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("runs:execute")),
) -> ScheduleResponse:
    return get_schedule_service(request).create(principal, agent_id, payload)


@router.put("/{agent_id}/schedules/{schedule_id}", response_model=ScheduleResponse)
async def update_schedule(
    request: Request,
    agent_id: str,
    schedule_id: str,
    payload: ScheduleRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("runs:execute")),
) -> ScheduleResponse:
    return get_schedule_service(request).update(principal, agent_id, schedule_id, payload)


@router.delete("/{agent_id}/schedules/{schedule_id}", status_code=204)
async def delete_schedule(
    request: Request,
    agent_id: str,
    schedule_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("runs:execute")),
) -> Response:
    get_schedule_service(request).delete(principal, agent_id, schedule_id)
    return Response(status_code=204)

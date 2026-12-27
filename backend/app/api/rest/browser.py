"""Authenticated browser endpoints reusing the SSRF-guarded web_search/web_fetch tools."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from app.api.dependencies import require_principal, require_scope
from app.domain.errors import AppError, not_found, validation_error
from app.services.principal import Principal
from app.tools.base import ToolExecutionContext

router = APIRouter(prefix="/browser", tags=["browser"])


class BrowserSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=300)
    max_results: int = Field(default=6, ge=1, le=10)


class BrowserFetchRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2000)


def _browser_ctx(request: Request, principal: Principal) -> ToolExecutionContext:
    data_dir: Path = request.app.state.settings.resolved_data_dir
    return ToolExecutionContext(
        agent_id=f"browser:{principal.user_id}",
        run_id=f"browser:{principal.request_id or 'interactive'}",
        workspace_dir=data_dir / "workspaces" / "browser",
        timeout_sec=20,
        max_output_bytes=524_288,
    )


@router.post("/search")
async def browser_search(
    request: Request,
    payload: BrowserSearchRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:read")),
) -> Any:
    handler = request.app.state.tool_registry.get_handler("web_search")
    if handler is None:
        raise not_found("web_search tool is not available.")
    try:
        return await handler(
            {"query": payload.query.strip(), "max_results": payload.max_results},
            _browser_ctx(request, principal),
        )
    except ValueError as exc:
        raise validation_error(str(exc)) from exc
    except RuntimeError as exc:
        raise AppError("BROWSER_ERROR", str(exc), status_code=502) from exc


@router.post("/fetch")
async def browser_fetch(
    request: Request,
    payload: BrowserFetchRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:read")),
) -> Any:
    url = payload.url.strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        raise validation_error("URL must start with http:// or https://.")
    handler = request.app.state.tool_registry.get_handler("web_fetch")
    if handler is None:
        raise not_found("web_fetch tool is not available.")
    try:
        return await handler({"url": url}, _browser_ctx(request, principal))
    except ValueError as exc:
        raise validation_error(str(exc)) from exc
    except RuntimeError as exc:
        raise AppError("BROWSER_ERROR", str(exc), status_code=502) from exc

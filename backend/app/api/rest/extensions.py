"""Plugins, MCP servers, and unified tool registry REST routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, Response

from app.api.dependencies import get_extension_service, require_principal, require_scope
from app.schemas.extensions import (
    McpSecretStatusResponse,
    McpSecretWriteRequest,
    McpServerCreateRequest,
    McpServerResponse,
    McpServerUpdateRequest,
    McpSyncResponse,
    PluginRegisterRequest,
    PluginResponse,
    RegisteredToolResponse,
    ToolUpdateRequest,
)
from app.schemas.system import LogEntryResponse
from app.services.principal import Principal

plugins_router = APIRouter(prefix="/plugins", tags=["plugins"])
mcp_router = APIRouter(prefix="/mcp", tags=["mcp"])
tools_router = APIRouter(prefix="/tools", tags=["tools"])


@plugins_router.get("", response_model=list[PluginResponse])
async def list_plugins(
    request: Request,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:read")),
) -> list[PluginResponse]:
    return get_extension_service(request).list_plugins(principal)


@plugins_router.post("/discover", response_model=list[PluginResponse])
async def discover_plugins(
    request: Request,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:control")),
) -> list[PluginResponse]:
    return get_extension_service(request).discover_plugins(principal)


@plugins_router.post("/register", response_model=PluginResponse, status_code=201)
async def register_plugin(
    request: Request,
    payload: PluginRegisterRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:control")),
) -> PluginResponse:
    return get_extension_service(request).register_plugin(principal, payload.directory)


@plugins_router.get("/{plugin_id}", response_model=PluginResponse)
async def get_plugin(
    request: Request,
    plugin_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:read")),
) -> PluginResponse:
    return get_extension_service(request).get_plugin(principal, plugin_id)


@plugins_router.post("/{plugin_id}/enable", response_model=PluginResponse)
async def enable_plugin(
    request: Request,
    plugin_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:control")),
) -> PluginResponse:
    return get_extension_service(request).set_plugin_enabled(principal, plugin_id, True)


@plugins_router.post("/{plugin_id}/disable", response_model=PluginResponse)
async def disable_plugin(
    request: Request,
    plugin_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:control")),
) -> PluginResponse:
    return get_extension_service(request).set_plugin_enabled(principal, plugin_id, False)


@plugins_router.post("/{plugin_id}/reload", response_model=PluginResponse)
async def reload_plugin(
    request: Request,
    plugin_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:control")),
) -> PluginResponse:
    return get_extension_service(request).reload_plugin(principal, plugin_id)


@plugins_router.delete("/{plugin_id}", status_code=204)
async def delete_plugin(
    request: Request,
    plugin_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:control")),
) -> Response:
    get_extension_service(request).delete_plugin(principal, plugin_id)
    return Response(status_code=204)


@mcp_router.get("/servers", response_model=list[McpServerResponse])
async def list_mcp_servers(
    request: Request,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:read")),
) -> list[McpServerResponse]:
    return get_extension_service(request).list_mcp_servers(principal)


@mcp_router.post("/servers", response_model=McpServerResponse, status_code=201)
async def create_mcp_server(
    request: Request,
    payload: McpServerCreateRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:control")),
) -> McpServerResponse:
    return get_extension_service(request).create_mcp_server(principal, payload)


@mcp_router.get("/servers/{server_id}", response_model=McpServerResponse)
async def get_mcp_server(
    request: Request,
    server_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:read")),
) -> McpServerResponse:
    return get_extension_service(request).get_mcp_server(principal, server_id)


@mcp_router.patch("/servers/{server_id}", response_model=McpServerResponse)
async def update_mcp_server(
    request: Request,
    server_id: str,
    payload: McpServerUpdateRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:control")),
) -> McpServerResponse:
    return get_extension_service(request).update_mcp_server(principal, server_id, payload)


@mcp_router.delete("/servers/{server_id}", status_code=204)
async def delete_mcp_server(
    request: Request,
    server_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:control")),
) -> Response:
    get_extension_service(request).delete_mcp_server(principal, server_id)
    return Response(status_code=204)


@mcp_router.post("/servers/{server_id}/connect", response_model=McpSyncResponse)
async def connect_mcp_server(
    request: Request,
    server_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:control")),
) -> McpSyncResponse:
    return await get_extension_service(request).connect_mcp_server(principal, server_id)


@mcp_router.post("/servers/{server_id}/disconnect", response_model=McpServerResponse)
async def disconnect_mcp_server(
    request: Request,
    server_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:control")),
) -> McpServerResponse:
    return get_extension_service(request).disconnect_mcp_server(principal, server_id)


@mcp_router.post("/servers/{server_id}/sync-tools", response_model=McpSyncResponse)
async def sync_mcp_server_tools(
    request: Request,
    server_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:control")),
) -> McpSyncResponse:
    return await get_extension_service(request).sync_mcp_tools(principal, server_id)


@mcp_router.put("/servers/{server_id}/secret", response_model=McpSecretStatusResponse)
async def set_mcp_server_secret(
    request: Request,
    server_id: str,
    payload: McpSecretWriteRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:control")),
) -> McpSecretStatusResponse:
    return get_extension_service(request).set_mcp_secret(
        principal, server_id, payload.token, payload.env_key
    )


@mcp_router.delete("/servers/{server_id}/secret", status_code=204)
async def delete_mcp_server_secret(
    request: Request,
    server_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:control")),
) -> Response:
    get_extension_service(request).delete_mcp_secret(principal, server_id)
    return Response(status_code=204)


@mcp_router.get("/servers/{server_id}/tools", response_model=list[RegisteredToolResponse])
async def list_mcp_server_tools(
    request: Request,
    server_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:read")),
) -> list[RegisteredToolResponse]:
    get_extension_service(request).get_mcp_server(principal, server_id)
    return get_extension_service(request).list_tools(
        principal, source_type="mcp", source_id=server_id
    )


@tools_router.get("", response_model=list[RegisteredToolResponse])
async def list_tools(
    request: Request,
    source_type: str | None = None,
    source_id: str | None = None,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:read")),
) -> list[RegisteredToolResponse]:
    return get_extension_service(request).list_tools(
        principal, source_type=source_type, source_id=source_id
    )


@tools_router.get("/history", response_model=list[LogEntryResponse])
async def list_tool_history(
    request: Request,
    agent_id: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:read")),
) -> list[LogEntryResponse]:
    return get_extension_service(request).list_tool_history(
        principal, agent_id=agent_id, limit=limit
    )


@tools_router.patch("/{tool_id}", response_model=RegisteredToolResponse)
async def update_tool(
    request: Request,
    tool_id: str,
    payload: ToolUpdateRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:control")),
) -> RegisteredToolResponse:
    return get_extension_service(request).update_tool(principal, tool_id, payload)

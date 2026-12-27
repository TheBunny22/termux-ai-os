"""Stateless Streamable HTTP MCP server endpoint supporting 2026-07-28 and 2025-11-25."""

from __future__ import annotations

import asyncio
import hmac
import json
import time
from collections import defaultdict, deque
from typing import Any

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from app.api.dependencies import get_system_service, require_principal
from app.api.mcp.dev_guard import DevModeState
from app.api.mcp.dev_tools import DEV_TOOL_MAP
from app.api.mcp.tools import TOOL_MAP, McpToolSpec, invoke_spec, validate_tool_arguments
from app.domain.enums import UserRole
from app.domain.errors import AppError
from app.security.rbac import has_role, has_scope
from app.security.redaction import redact_mapping, redact_text
from app.services.principal import Principal

router = APIRouter(tags=["mcp-server"])

SUPPORTED_PROTOCOL_VERSIONS: tuple[str, ...] = ("2026-07-28", "2025-11-25")
LATEST_PROTOCOL_VERSION = SUPPORTED_PROTOCOL_VERSIONS[0]
_SERVER_INFO = {"name": "termux-ai-os", "version": "0.5.0"}
_READ_ONLY_INSTRUCTIONS = (
    "Read-only Termux AI OS MCP server (Tier 1). Exposes only scoped inspection tools; "
    "no shell execution, mutations, or secret access."
)
_DEV_MODE_INSTRUCTIONS = (
    "Termux AI OS MCP server (Tier 1 + Tier 2 Developer Mode). Exposes inspection tools "
    "plus scoped file/git/test/lint/agent/command tools on branch ai-dev with checkpoints "
    "and audit logging. Secrets, DB files, and auth/dev-guard code remain blocked."
)


def _server_instructions(principal: Principal, *, request: Request) -> str:
    if (
        _dev_active(request)
        and has_role(principal.role, UserRole.ADMIN)
        and has_scope(principal.scopes, "dev:write")
    ):
        return _DEV_MODE_INSTRUCTIONS
    return _READ_ONLY_INSTRUCTIONS
_MAX_OUTPUT_BYTES = 65_536
_RATE_WINDOW_SEC = 60.0
_UNSUPPORTED_VERSION_CODE = -32022

_ERROR_CODES: dict[str, int] = {
    "PARSE_ERROR": -32700,
    "INVALID_REQUEST": -32600,
    "METHOD_NOT_FOUND": -32601,
    "VALIDATION_ERROR": -32602,
    "INTERNAL_ERROR": -32603,
    "UNAUTHENTICATED": -32001,
    "FORBIDDEN": -32002,
    "NOT_FOUND": -32003,
    "RATE_LIMITED": -32005,
    "POLICY_DENIED": -32006,
}


def _rpc_error(
    req_id: Any, code: int, message: str, data: dict[str, Any] | None = None
) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if data:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


def _rpc_result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _is_origin_allowed(request: Request) -> bool:
    origin = request.headers.get("origin")
    if not origin:
        # Non-browser CLI/desktop MCP clients typically omit Origin.
        return True
    settings = request.app.state.settings
    allowed = set(settings.cors_origin_list) | set(settings.mcp_allowed_origin_list)
    host = request.headers.get("host", "")
    if host:
        allowed.add(f"http://{host}")
        allowed.add(f"https://{host}")
    return origin in allowed


def _check_rate_limit(request: Request, principal: Principal) -> bool:
    buckets: dict[str, deque[float]] | None = getattr(request.app.state, "mcp_rate_buckets", None)
    if buckets is None:
        buckets = defaultdict(deque)
        request.app.state.mcp_rate_buckets = buckets

    limit = int(request.app.state.settings.mcp_rate_limit_per_min)
    key = principal.token_id or principal.session_id or principal.user_id
    now = time.monotonic()
    bucket = buckets[key]
    while bucket and now - bucket[0] > _RATE_WINDOW_SEC:
        bucket.popleft()
    if len(bucket) >= limit:
        return False
    bucket.append(now)
    return True


def _extract_requested_version(request: Request, params: dict[str, Any]) -> str | None:
    meta = params.get("_meta")
    if isinstance(meta, dict):
        ver = meta.get("io.modelcontextprotocol/protocolVersion")
        if isinstance(ver, str) and ver.strip():
            return ver.strip()
    param_ver = params.get("protocolVersion")
    if isinstance(param_ver, str) and param_ver.strip():
        return param_ver.strip()
    header_ver = request.headers.get("mcp-protocol-version", "").strip()
    return header_ver or None


def _unsupported_version_response(req_id: Any, requested: str) -> JSONResponse:
    return JSONResponse(
        status_code=200,
        content=_rpc_error(
            req_id,
            _UNSUPPORTED_VERSION_CODE,
            f"Unsupported MCP protocol version '{requested}'.",
            {"supportedVersions": list(SUPPORTED_PROTOCOL_VERSIONS)},
        ),
    )


def _authenticate_static_token(request: Request) -> Principal | None:
    """Optional env-configured static Bearer token for restart-proof MCP clients."""
    expected: str | None = request.app.state.settings.mcp_static_token
    if not expected:
        return None
    auth_header = request.headers.get("authorization", "")
    if not auth_header.lower().startswith("bearer "):
        return None
    provided = auth_header[7:].strip()
    if not provided or not hmac.compare_digest(provided, expected):
        return None
    return Principal(
        user_id="env-mcp-client",
        username="mcp-env-token",
        role=UserRole.ADMIN,
        auth_type="api_token",
        token_id="env-static",
        scopes=[
            "settings:read",
            "agents:read",
            "agents:control",
            "providers:read",
            "tools:read",
            "logs:read",
            "runs:execute",
            "dev:read",
            "dev:write",
        ],
        ip_address=request.client.host if request.client else None,
        request_id=getattr(request.state, "request_id", None),
    )


def _all_tools() -> dict[str, McpToolSpec]:
    return {**TOOL_MAP, **DEV_TOOL_MAP}


def _dev_active(request: Request | None) -> bool:
    if request is None:
        return False
    state: DevModeState | None = getattr(request.app.state, "dev_mode_state", None)
    return state is not None and state.is_active()


def _tool_permitted(
    principal: Principal, tool_name: str, *, request: Request | None = None
) -> bool:
    spec = _all_tools().get(tool_name)
    if spec is None:
        return False
    if spec.tier == 2 and not _dev_active(request):
        return False
    return has_role(principal.role, spec.min_role) and has_scope(
        principal.scopes, spec.required_scope
    )


def _format_tool_payload(data: Any) -> tuple[str, dict[str, Any] | list[Any] | None, bool]:
    redacted_data = (
        redact_mapping(data)
        if isinstance(data, dict)
        else [redact_mapping(item) if isinstance(item, dict) else item for item in data]
        if isinstance(data, list)
        else data
    )
    text = redact_text(json.dumps(redacted_data, ensure_ascii=False))
    encoded = text.encode("utf-8")
    truncated = len(encoded) > _MAX_OUTPUT_BYTES
    if truncated:
        text = encoded[:_MAX_OUTPUT_BYTES].decode("utf-8", errors="ignore")
        structured: dict[str, Any] | list[Any] | None = None
    elif isinstance(redacted_data, dict):
        structured = redacted_data
    elif isinstance(redacted_data, list):
        structured = {"items": redacted_data}
    else:
        structured = {"value": redacted_data}
    return text, structured, truncated


def _audit(
    request: Request,
    principal: Principal,
    *,
    action: str,
    tool_name: str | None,
    outcome: str,
    metadata: dict[str, object] | None = None,
) -> None:
    safe_meta = redact_mapping(metadata) if metadata else None
    get_system_service(request).record_audit(
        principal,
        action=action,
        target_type="mcp_tool" if tool_name else "mcp_server",
        target_id=tool_name,
        outcome=outcome,
        metadata=safe_meta,
    )


@router.get("/mcp", include_in_schema=False)
@router.delete("/mcp", include_in_schema=False)
async def mcp_method_not_allowed() -> Response:
    return JSONResponse(
        status_code=405,
        headers={"Allow": "POST"},
        content=_rpc_error(
            None,
            -32600,
            "Only stateless HTTP POST requests are supported at /mcp.",
        ),
    )


@router.post("/mcp")
async def mcp_streamable_http_endpoint(request: Request) -> Response:
    """Handle MCP Streamable HTTP JSON-RPC 2.0 requests (stateless core)."""
    if not _is_origin_allowed(request):
        return JSONResponse(
            status_code=403,
            content=_rpc_error(None, -32006, "Untrusted Origin header rejected."),
        )

    try:
        principal = _authenticate_static_token(request) or require_principal(request)
    except AppError as exc:
        base = (
            (request.app.state.settings.oauth_issuer or str(request.base_url)).rstrip("/")
        )
        headers = (
            {
                "WWW-Authenticate": (
                    'Bearer realm="termux-ai-os-mcp", '
                    f'resource_metadata="{base}/.well-known/oauth-protected-resource", '
                    'scope="settings:read agents:read providers:read tools:read logs:read '
                    'agents:control runs:execute dev:read dev:write"'
                )
            }
            if exc.status_code == 401
            else None
        )
        return JSONResponse(
            status_code=exc.status_code,
            headers=headers,
            content=_rpc_error(
                None,
                _ERROR_CODES.get(exc.code, -32001),
                exc.message,
            ),
        )

    if not _check_rate_limit(request, principal):
        _audit(
            request,
            principal,
            action="mcp.rate_limited",
            tool_name=None,
            outcome="denied",
        )
        return JSONResponse(
            status_code=429,
            content=_rpc_error(None, -32005, "MCP rate limit exceeded. Try again shortly."),
        )

    raw = await request.body()
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JSONResponse(status_code=400, content=_rpc_error(None, -32700, "Parse error."))

    if not isinstance(body, dict):
        return JSONResponse(
            status_code=400,
            content=_rpc_error(None, -32600, "Batch and non-object requests are not supported."),
        )

    req_id = body.get("id")
    if body.get("jsonrpc") != "2.0" or not isinstance(body.get("method"), str):
        return JSONResponse(
            status_code=400,
            content=_rpc_error(req_id, -32600, "Invalid JSON-RPC 2.0 request envelope."),
        )

    method = str(body["method"])
    params = body.get("params") if body.get("params") is not None else {}
    if not isinstance(params, dict):
        return JSONResponse(
            status_code=200,
            content=_rpc_error(req_id, -32602, "Params must be a JSON object."),
        )

    requested_ver = _extract_requested_version(request, params)
    if requested_ver and requested_ver not in SUPPORTED_PROTOCOL_VERSIONS:
        return _unsupported_version_response(req_id, requested_ver)

    if method == "notifications/initialized":
        return Response(status_code=202)

    if method == "server/discover":
        return JSONResponse(
            status_code=200,
            content=_rpc_result(
                req_id,
                {
                    "resultType": "complete",
                    "supportedVersions": list(SUPPORTED_PROTOCOL_VERSIONS),
                    "capabilities": {"tools": {"listChanged": False}},
                    "_meta": {"io.modelcontextprotocol/serverInfo": _SERVER_INFO},
                    "instructions": _server_instructions(principal, request=request),
                    "ttlMs": 60_000,
                    "cacheScope": "private",
                },
            ),
        )

    if method == "initialize":
        negotiated = requested_ver or "2025-11-25"
        return JSONResponse(
            status_code=200,
            content=_rpc_result(
                req_id,
                {
                    "protocolVersion": negotiated,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": _SERVER_INFO,
                    "instructions": _server_instructions(principal, request=request),
                },
            ),
        )

    if method == "ping":
        return JSONResponse(status_code=200, content=_rpc_result(req_id, {}))

    if method == "tools/list":
        visible = [
            {
                "name": spec.name,
                "description": spec.description,
                "inputSchema": spec.input_schema,
                "annotations": {
                    "readOnlyHint": spec.read_only,
                    "destructiveHint": spec.destructive_hint,
                },
            }
            for spec in _all_tools().values()
            if _tool_permitted(principal, spec.name, request=request)
        ]
        dev_on = _dev_active(request)
        get_system_service(request).record_event_log(
            category="mcp",
            source="mcp.tools_list",
            message=(
                f"MCP tools/list served {len(visible)} tools "
                f"(auth={principal.auth_type}, dev_mode={dev_on})"
            ),
            payload={
                "event": "mcp.tools_list",
                "auth_type": principal.auth_type,
                "client_name": principal.username,
                "scopes": list(principal.scopes) if principal.scopes is not None else ["*"],
                "dev_mode": dev_on,
                "tool_count": len(visible),
            },
        )
        return JSONResponse(status_code=200, content=_rpc_result(req_id, {"tools": visible}))

    if method == "tools/call":
        tool_name = params.get("name")
        if not isinstance(tool_name, str) or not tool_name.strip():
            return JSONResponse(
                status_code=200,
                content=_rpc_error(req_id, -32602, "Parameter 'name' must be a non-empty string."),
            )
        tool_name = tool_name.strip()
        spec = _all_tools().get(tool_name)
        if spec is None:
            _audit(
                request,
                principal,
                action="mcp.tool_denied",
                tool_name=tool_name,
                outcome="denied",
                metadata={"reason": "unknown_tool"},
            )
            return JSONResponse(
                status_code=200,
                content=_rpc_error(req_id, -32601, f"Tool '{tool_name}' is not available."),
            )

        if not _tool_permitted(principal, tool_name, request=request):
            _audit(
                request,
                principal,
                action="mcp.tool_denied",
                tool_name=tool_name,
                outcome="denied",
                metadata={"required_scope": spec.required_scope},
            )
            return JSONResponse(
                status_code=200,
                content=_rpc_error(
                    req_id,
                    -32002,
                    f"Caller lacks permission or scope '{spec.required_scope}' for '{tool_name}'.",
                ),
            )

        raw_args = params.get("arguments") if params.get("arguments") is not None else {}
        try:
            clean_args = validate_tool_arguments(spec.input_schema, raw_args)
        except AppError as exc:
            _audit(
                request,
                principal,
                action="mcp.tool_denied",
                tool_name=tool_name,
                outcome="failure",
                metadata={"reason": exc.message},
            )
            return JSONResponse(
                status_code=200,
                content=_rpc_error(req_id, _ERROR_CODES.get(exc.code, -32602), exc.message),
            )

        timeout_sec = float(request.app.state.settings.mcp_tool_timeout_sec)
        started = time.monotonic()
        try:
            data = await asyncio.wait_for(
                invoke_spec(spec, request, principal, clean_args),
                timeout=timeout_sec,
            )
            text, structured, truncated = _format_tool_payload(data)
            duration_ms = int((time.monotonic() - started) * 1000)
            _audit(
                request,
                principal,
                action="mcp.tool_called",
                tool_name=tool_name,
                outcome="success",
                metadata={
                    "duration_ms": duration_ms,
                    "truncated": truncated,
                    "arguments": clean_args,
                },
            )
            result_obj: dict[str, Any] = {
                "content": [{"type": "text", "text": text}],
                "isError": False,
            }
            if structured is not None:
                result_obj["structuredContent"] = structured
            return JSONResponse(status_code=200, content=_rpc_result(req_id, result_obj))
        except TimeoutError:
            _audit(
                request,
                principal,
                action="mcp.tool_failed",
                tool_name=tool_name,
                outcome="failure",
                metadata={"reason": "timeout", "timeout_sec": timeout_sec},
            )
            return JSONResponse(
                status_code=200,
                content=_rpc_result(
                    req_id,
                    {
                        "content": [
                            {
                                "type": "text",
                                "text": f"Tool '{tool_name}' timed out after {timeout_sec:.0f}s.",
                            }
                        ],
                        "isError": True,
                    },
                ),
            )
        except AppError as exc:
            _audit(
                request,
                principal,
                action="mcp.tool_failed",
                tool_name=tool_name,
                outcome="failure",
                metadata={"error_code": exc.code},
            )
            return JSONResponse(
                status_code=200,
                content=_rpc_result(
                    req_id,
                    {
                        "content": [{"type": "text", "text": redact_text(exc.message)}],
                        "isError": True,
                    },
                ),
            )
        except Exception:
            _audit(
                request,
                principal,
                action="mcp.tool_failed",
                tool_name=tool_name,
                outcome="failure",
                metadata={"error_code": "INTERNAL_ERROR"},
            )
            return JSONResponse(
                status_code=200,
                content=_rpc_error(req_id, -32603, "Internal server error."),
            )

    return JSONResponse(
        status_code=200,
        content=_rpc_error(req_id, -32601, f"Method '{method}' not found."),
    )

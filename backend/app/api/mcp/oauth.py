"""OAuth 2.1 + PKCE (S256) server endpoints and mobile-first browser flow for MCP connectors."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from app.api.dependencies import (
    SESSION_COOKIE_NAME,
    get_auth_service,
    get_client_ip,
    get_request_id,
    get_system_service,
    require_principal,
    require_scope,
)
from app.api.mcp.dev_guard import COMMAND_ALLOWLIST, DevModeState
from app.api.mcp.dev_tools import DEV_TOOL_MAP
from app.api.mcp.oauth_pages import connected_page, consent_page, error_page, login_page
from app.api.mcp.tools import TOOL_MAP
from app.domain.enums import UserRole
from app.domain.errors import AppError
from app.schemas.auth import LoginRequest
from app.security.rbac import DOCUMENTED_TOKEN_SCOPES, has_role
from app.security.tokens import hash_token

router = APIRouter(tags=["oauth"])

_CODE_TTL_SEC = 60.0
_PENDING_TTL_SEC = 600.0
_TOKEN_TTL_HOURS = 1
_OAUTH_CSRF_COOKIE = "tao_oauth_csrf"

_READ_ONLY_DEFAULT_SCOPES = (
    "settings:read",
    "agents:read",
    "providers:read",
    "tools:read",
    "logs:read",
)
_FULL_WRITE_SCOPES = (
    "settings:read",
    "agents:read",
    "providers:read",
    "tools:read",
    "logs:read",
    "agents:control",
    "runs:execute",
    "dev:read",
    "dev:write",
)
_OAUTH_SUPPORTED_SCOPES = _FULL_WRITE_SCOPES

_HTML_SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; "
        "form-action 'self' https: http:; frame-ancestors 'none'; base-uri 'none'"
    ),
}


@dataclass
class _OAuthClient:
    client_id: str
    client_name: str
    redirect_uris: list[str]


@dataclass
class _AuthCode:
    code: str
    client_id: str
    redirect_uri: str
    code_challenge: str
    scopes: list[str]
    user_id: str
    expires_at: float


@dataclass
class _PendingAuthRequest:
    req_id: str
    client_id: str
    client_name: str
    redirect_uri: str
    code_challenge: str
    requested_scopes: list[str]
    state: str
    csrf_token: str
    expires_at: float
    used: bool = False


def _issuer(request: Request) -> str:
    configured: str | None = request.app.state.settings.oauth_issuer
    if configured:
        return configured.rstrip("/")
    fwd_host = (request.headers.get("x-forwarded-host") or "").split(",")[0].strip()
    fwd_proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if fwd_host and fwd_proto in {"http", "https"}:
        return f"{fwd_proto}://{fwd_host}".rstrip("/")
    return str(request.base_url).rstrip("/")


def _is_https(request: Request) -> bool:
    if request.app.state.settings.cookie_secure:
        return True
    fwd_proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if fwd_proto == "https":
        return True
    if request.url.scheme == "https":
        return True
    return _issuer(request).startswith("https://")


def _wants_html(request: Request) -> bool:
    accept = request.headers.get("accept", "").lower()
    return "text/html" in accept or "application/xhtml+xml" in accept


def _html_response(content: str, status_code: int = 200) -> HTMLResponse:
    return HTMLResponse(content=content, status_code=status_code, headers=_HTML_SECURITY_HEADERS)


def _browser_or_json_error(
    request: Request,
    *,
    status_code: int,
    error_code: str,
    title: str,
    message: str,
) -> Response:
    if _wants_html(request):
        return _html_response(error_page(title=title, message=message), status_code=status_code)
    return JSONResponse(
        status_code=status_code,
        content={"error": error_code, "message": message},
    )


def _clients_file(request: Request) -> Path:
    data_dir: Path = request.app.state.settings.resolved_data_dir
    return data_dir / "secrets" / "oauth_clients.json"


def _load_clients(path: Path) -> dict[str, _OAuthClient]:
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, _OAuthClient] = {}
    for cid, entry in raw.items():
        if (
            isinstance(cid, str)
            and isinstance(entry, dict)
            and isinstance(entry.get("redirect_uris"), list)
        ):
            out[cid] = _OAuthClient(
                client_id=cid,
                client_name=str(entry.get("client_name") or "MCP Client")[:80],
                redirect_uris=[str(u) for u in entry["redirect_uris"]],
            )
    return out


def _save_clients(path: Path, clients: dict[str, _OAuthClient]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {cid: asdict(client) for cid, client in clients.items()}
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.chmod(path, 0o600)


def _store(
    request: Request,
) -> tuple[dict[str, _OAuthClient], dict[str, _AuthCode], dict[str, _PendingAuthRequest]]:
    clients: dict[str, _OAuthClient] | None = getattr(request.app.state, "oauth_clients", None)
    codes: dict[str, _AuthCode] | None = getattr(request.app.state, "oauth_codes", None)
    pending: dict[str, _PendingAuthRequest] | None = getattr(
        request.app.state, "oauth_pending", None
    )
    if clients is None:
        clients = _load_clients(_clients_file(request))
        request.app.state.oauth_clients = clients
    if codes is None:
        codes = {}
        request.app.state.oauth_codes = codes
    if pending is None:
        pending = {}
        request.app.state.oauth_pending = pending
    return clients, codes, pending


def _get_valid_pending(
    pending_map: dict[str, _PendingAuthRequest], req_id: str
) -> _PendingAuthRequest | None:
    now = time.monotonic()
    for key in [k for k, v in pending_map.items() if v.used or now > v.expires_at]:
        pending_map.pop(key, None)
    item = pending_map.get(req_id)
    if item is None or item.used or now > item.expires_at:
        return None
    return item


def _pkce_s256(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _filter_scopes(raw_scope: str) -> list[str]:
    requested = [s for s in raw_scope.split() if s]
    if not requested:
        return list(_READ_ONLY_DEFAULT_SCOPES)
    allowed = set(_OAUTH_SUPPORTED_SCOPES) & DOCUMENTED_TOKEN_SCOPES
    return list(dict.fromkeys(s for s in requested if s in allowed))


def _redirect_domain(redirect_uri: str) -> str:
    parsed = urlparse(redirect_uri)
    return parsed.netloc or parsed.scheme or "unknown"


def _set_oauth_csrf_cookie(response: Response, token: str, *, secure: bool) -> None:
    response.set_cookie(
        key=_OAUTH_CSRF_COOKIE,
        value=token,
        httponly=True,
        samesite="lax",
        secure=secure,
        max_age=int(_PENDING_TTL_SEC),
        path="/oauth",
    )


def _verify_csrf(request: Request, pending: _PendingAuthRequest, form_token: str) -> bool:
    cookie_token = request.cookies.get(_OAUTH_CSRF_COOKIE, "")
    if not cookie_token or not form_token:
        return False
    return hmac.compare_digest(cookie_token, pending.csrf_token) and hmac.compare_digest(
        form_token, pending.csrf_token
    )


async def _read_form_multi(request: Request) -> dict[str, list[str]]:
    raw = (await request.body()).decode("utf-8", errors="replace")
    return parse_qs(raw, keep_blank_values=True)


async def _read_form(request: Request) -> dict[str, str]:
    parsed = await _read_form_multi(request)
    return {k: v[0] for k, v in parsed.items() if v}


@router.get("/api/v1/mcp/dev-status")
async def mcp_dev_status(
    request: Request,
    _principal: Any = Depends(require_principal),
    _: None = Depends(require_scope("tools:read")),
) -> JSONResponse:
    """Report live MCP Dev Mode status, auth methods, and connected Tier 1 / Tier 2 tools."""
    state: DevModeState | None = getattr(request.app.state, "dev_mode_state", None)
    active = state is not None and state.is_active()
    static_configured = bool(request.app.state.settings.mcp_static_token)
    auth_methods = (["env_static_token"] if static_configured else []) + [
        "oauth2_pkce",
        "api_token",
        "session",
    ]
    return JSONResponse(
        {
            "dev_mode_enabled": bool(state and state.enabled),
            "dev_mode_active": active,
            "remaining_seconds": int(state.remaining_seconds()) if state else 0,
            "dev_branch": str(request.app.state.settings.dev_branch),
            "last_checkpoint": state.last_checkpoint if state else None,
            "auth_methods": auth_methods,
            "command_allowlist": sorted(COMMAND_ALLOWLIST),
            "tier1_tools": [
                {"name": s.name, "readOnlyHint": s.read_only} for s in TOOL_MAP.values()
            ],
            "tier2_tools": [
                {
                    "name": s.name,
                    "scope": s.required_scope,
                    "readOnlyHint": s.read_only,
                    "destructiveHint": s.destructive_hint,
                    "active": active,
                }
                for s in DEV_TOOL_MAP.values()
            ],
        }
    )


@router.get("/.well-known/oauth-protected-resource")
async def protected_resource_metadata(request: Request) -> JSONResponse:
    base = _issuer(request)
    return JSONResponse(
        {
            "resource": f"{base}/mcp",
            "authorization_servers": [base],
            "scopes_supported": list(_OAUTH_SUPPORTED_SCOPES),
            "bearer_methods_supported": ["header"],
        }
    )


@router.get("/.well-known/oauth-authorization-server")
async def authorization_server_metadata(request: Request) -> JSONResponse:
    base = _issuer(request)
    return JSONResponse(
        {
            "issuer": base,
            "authorization_endpoint": f"{base}/oauth/authorize",
            "token_endpoint": f"{base}/oauth/token",
            "registration_endpoint": f"{base}/oauth/register",
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none"],
            "scopes_supported": list(_OAUTH_SUPPORTED_SCOPES),
        }
    )


@router.post("/oauth/register")
async def register_client(request: Request) -> JSONResponse:
    try:
        body: Any = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"error": "invalid_client_metadata"})
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"error": "invalid_client_metadata"})
    uris = body.get("redirect_uris")
    if not isinstance(uris, list) or not uris or not all(isinstance(u, str) for u in uris):
        return JSONResponse(status_code=400, content={"error": "invalid_redirect_uri"})
    client_id = f"mcp_{secrets.token_urlsafe(16)}"
    name = str(body.get("client_name") or "MCP Client")[:80]
    clients, _, _ = _store(request)
    clients[client_id] = _OAuthClient(client_id=client_id, client_name=name, redirect_uris=uris)
    _save_clients(_clients_file(request), clients)
    return JSONResponse(
        status_code=201,
        content={
            "client_id": client_id,
            "client_name": name,
            "redirect_uris": uris,
            "token_endpoint_auth_method": "none",
        },
    )


@router.get("/oauth/authorize")
async def authorize_prompt(
    request: Request,
    response_type: str,
    client_id: str,
    redirect_uri: str,
    code_challenge: str,
    code_challenge_method: str = "S256",
    scope: str = "",
    state: str = "",
) -> Response:
    if response_type != "code" or code_challenge_method != "S256" or not code_challenge.strip():
        return _browser_or_json_error(
            request,
            status_code=400,
            error_code="unsupported_response_type",
            title="Invalid authorization request",
            message="Only OAuth authorization code flow with PKCE S256 is supported.",
        )
    clients, _, pending_map = _store(request)
    client = clients.get(client_id)
    if client is None or redirect_uri not in client.redirect_uris:
        return _browser_or_json_error(
            request,
            status_code=400,
            error_code="invalid_client",
            title="Invalid client or redirect URL",
            message="This connector is not registered or its redirect URL does not match.",
        )

    req_id = secrets.token_urlsafe(24)
    csrf_token = secrets.token_urlsafe(24)
    pending_map[req_id] = _PendingAuthRequest(
        req_id=req_id,
        client_id=client.client_id,
        client_name=client.client_name,
        redirect_uri=redirect_uri,
        code_challenge=code_challenge.strip(),
        requested_scopes=_filter_scopes(scope),
        state=state,
        csrf_token=csrf_token,
        expires_at=time.monotonic() + _PENDING_TTL_SEC,
    )

    base = _issuer(request)
    try:
        principal = require_principal(request)
    except AppError:
        resp = RedirectResponse(f"{base}/oauth/login?req={req_id}", status_code=302)
        _set_oauth_csrf_cookie(resp, csrf_token, secure=_is_https(request))
        return resp
    if not has_role(principal.role, UserRole.ADMIN):
        pending_map.pop(req_id, None)
        return _browser_or_json_error(
            request,
            status_code=403,
            error_code="access_denied",
            title="Admin access required",
            message="Only an administrator can authorize MCP connectors.",
        )

    resp = RedirectResponse(f"{base}/oauth/consent?req={req_id}", status_code=302)
    _set_oauth_csrf_cookie(resp, csrf_token, secure=_is_https(request))
    return resp


@router.get("/oauth/login")
async def oauth_login_get(request: Request, req: str = "") -> Response:
    _, _, pending_map = _store(request)
    pending = _get_valid_pending(pending_map, req)
    if pending is None:
        return _html_response(
            error_page(
                title="Request expired",
                message="This sign-in link has expired or was already used.",
            ),
            status_code=400,
        )
    base = _issuer(request)
    page = login_page(
        action_url=f"{base}/oauth/login",
        req_id=pending.req_id,
        csrf_token=pending.csrf_token,
        client_name=pending.client_name,
        redirect_domain=_redirect_domain(pending.redirect_uri),
    )
    resp = _html_response(page)
    _set_oauth_csrf_cookie(resp, pending.csrf_token, secure=_is_https(request))
    return resp


@router.post("/oauth/login")
async def oauth_login_post(request: Request) -> Response:
    form = await _read_form(request)
    req_id = form.get("req", "")
    csrf_token = form.get("csrf_token", "")
    username = form.get("username", "").strip()
    password = form.get("password", "")

    _, _, pending_map = _store(request)
    pending = _get_valid_pending(pending_map, req_id)
    if pending is None:
        return _html_response(
            error_page(
                title="Request expired",
                message="This sign-in link has expired or was already used.",
            ),
            status_code=400,
        )
    if not _verify_csrf(request, pending, csrf_token):
        return _html_response(
            error_page(
                title="Security check failed",
                message="Missing or invalid CSRF token. Please restart from Claude.",
            ),
            status_code=403,
        )

    base = _issuer(request)
    try:
        user, raw_session, raw_csrf, _expires_at = get_auth_service(request).login(
            LoginRequest(username=username, password=password),
            user_agent=request.headers.get("user-agent"),
            ip_address=get_client_ip(request),
            request_id=get_request_id(request),
        )
    except AppError as exc:
        msg = (
            "Too many login attempts. Please wait a moment and try again."
            if exc.status_code == 429
            else "Invalid username or password."
        )
        return _html_response(
            login_page(
                action_url=f"{base}/oauth/login",
                req_id=pending.req_id,
                csrf_token=pending.csrf_token,
                client_name=pending.client_name,
                redirect_domain=_redirect_domain(pending.redirect_uri),
                error=msg,
            ),
            status_code=exc.status_code,
        )

    if not has_role(user.role, UserRole.ADMIN):
        pending.used = True
        return _html_response(
            error_page(
                title="Admin access required",
                message="Only an administrator can authorize MCP connectors.",
            ),
            status_code=403,
        )

    settings = request.app.state.settings
    secure = _is_https(request)
    resp = RedirectResponse(f"{base}/oauth/consent?req={pending.req_id}", status_code=303)
    resp.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_session,
        httponly=True,
        samesite="lax",
        secure=secure,
        max_age=settings.session_ttl_hours * 3600,
        path="/",
    )
    resp.set_cookie(
        key="tao_csrf",
        value=raw_csrf,
        httponly=False,
        samesite="lax",
        secure=secure,
        max_age=settings.session_ttl_hours * 3600,
        path="/",
    )
    _set_oauth_csrf_cookie(resp, pending.csrf_token, secure=secure)
    return resp


@router.get("/oauth/consent")
async def oauth_consent_get(request: Request, req: str = "") -> Response:
    _, _, pending_map = _store(request)
    pending = _get_valid_pending(pending_map, req)
    if pending is None:
        return _html_response(
            error_page(
                title="Request expired",
                message="This authorization request has expired or was already used.",
            ),
            status_code=400,
        )
    base = _issuer(request)
    try:
        principal = require_principal(request)
    except AppError:
        resp = RedirectResponse(f"{base}/oauth/login?req={pending.req_id}", status_code=302)
        _set_oauth_csrf_cookie(resp, pending.csrf_token, secure=_is_https(request))
        return resp
    if not has_role(principal.role, UserRole.ADMIN):
        pending.used = True
        return _html_response(
            error_page(
                title="Admin access required",
                message="Only an administrator can authorize MCP connectors.",
            ),
            status_code=403,
        )

    write_requested = "dev:write" in pending.requested_scopes
    page = consent_page(
        action_url=f"{base}/oauth/consent",
        req_id=pending.req_id,
        csrf_token=pending.csrf_token,
        client_name=pending.client_name,
        redirect_domain=_redirect_domain(pending.redirect_uri),
        write_requested=write_requested,
    )
    html_resp = _html_response(page)
    _set_oauth_csrf_cookie(html_resp, pending.csrf_token, secure=_is_https(request))
    return html_resp


def _require_session_principal(request: Request) -> Any:
    """Authenticate session cookie for HTML form POSTs protected by oauth CSRF cookie+field."""
    session_token = request.cookies.get(SESSION_COOKIE_NAME)
    if not session_token:
        raise AppError("UNAUTHENTICATED", "Authentication required.", status_code=401)
    return get_auth_service(request).authenticate_session(
        session_token,
        ip_address=get_client_ip(request),
        request_id=get_request_id(request),
    )


@router.post("/oauth/consent")
async def oauth_consent_post(request: Request) -> Response:
    form = await _read_form(request)
    req_id = form.get("req", "")
    csrf_token = form.get("csrf_token", "")
    decision = form.get("decision", "deny")
    access_mode = form.get("access_mode", "read_only")

    clients, codes, pending_map = _store(request)
    pending = _get_valid_pending(pending_map, req_id)
    if pending is None:
        return _html_response(
            error_page(
                title="Request expired",
                message="This authorization request has expired or was already used.",
            ),
            status_code=400,
        )
    if not _verify_csrf(request, pending, csrf_token):
        return _html_response(
            error_page(
                title="Security check failed",
                message="Missing or invalid CSRF token. Please restart from Claude.",
            ),
            status_code=403,
        )
    try:
        principal = _require_session_principal(request)
    except AppError:
        base = _issuer(request)
        return RedirectResponse(f"{base}/oauth/login?req={pending.req_id}", status_code=302)
    if not has_role(principal.role, UserRole.ADMIN):
        pending.used = True
        return _html_response(
            error_page(
                title="Admin access required",
                message="Only an administrator can authorize MCP connectors.",
            ),
            status_code=403,
        )

    client = clients.get(pending.client_id)
    if client is None or pending.redirect_uri not in client.redirect_uris:
        pending.used = True
        return _html_response(
            error_page(
                title="Invalid client",
                message="This connector is no longer valid.",
            ),
            status_code=400,
        )

    # Single-use request consumption before redirecting.
    pending.used = True
    pending_map.pop(pending.req_id, None)

    dev_state: DevModeState | None = getattr(request.app.state, "dev_mode_state", None)
    dev_on = dev_state is not None and dev_state.is_active()
    if decision != "approve":
        get_system_service(request).record_event_log(
            category="mcp",
            source="mcp.oauth_consent",
            message=f"OAuth consent denied for {pending.client_name}",
            payload={
                "event": "mcp.oauth_consent",
                "auth_type": "oauth2",
                "client_name": pending.client_name,
                "decision": "deny",
                "access_mode": "none",
                "scopes": [],
                "dev_mode": dev_on,
                "tool_count": 0,
            },
        )
        params: dict[str, str] = {"error": "access_denied"}
        if pending.state:
            params["state"] = pending.state
        return RedirectResponse(f"{pending.redirect_uri}?{urlencode(params)}", status_code=302)

    scopes = (
        list(_FULL_WRITE_SCOPES)
        if access_mode == "write"
        else list(_READ_ONLY_DEFAULT_SCOPES)
    )
    granted_tool_count = (
        len(TOOL_MAP) + len(DEV_TOOL_MAP) if access_mode == "write" and dev_on else len(TOOL_MAP)
    )
    get_system_service(request).record_event_log(
        category="mcp",
        source="mcp.oauth_consent",
        message=(
            f"OAuth consent approved for {pending.client_name} "
            f"(mode={access_mode}, tools={granted_tool_count})"
        ),
        payload={
            "event": "mcp.oauth_consent",
            "auth_type": "oauth2",
            "client_name": pending.client_name,
            "decision": "approve",
            "access_mode": access_mode,
            "scopes": scopes,
            "dev_mode": dev_on,
            "tool_count": granted_tool_count,
        },
    )
    code = secrets.token_urlsafe(32)
    codes[code] = _AuthCode(
        code=code,
        client_id=pending.client_id,
        redirect_uri=pending.redirect_uri,
        code_challenge=pending.code_challenge,
        scopes=scopes,
        user_id=principal.user_id,
        expires_at=time.monotonic() + _CODE_TTL_SEC,
    )
    params = {"code": code}
    if pending.state:
        params["state"] = pending.state
    redirect_url = f"{pending.redirect_uri}?{urlencode(params)}"
    return _html_response(
        connected_page(client_name=pending.client_name, redirect_url=redirect_url)
    )


@router.post("/oauth/authorize")
async def authorize_decision(request: Request) -> Response:
    """Direct form POST endpoint retained for programmatic OAuth PKCE clients/tests."""
    multi = await _read_form_multi(request)
    form = {k: v[0] for k, v in multi.items() if v}
    client_id = form.get("client_id", "")
    redirect_uri = form.get("redirect_uri", "")
    code_challenge = form.get("code_challenge", "")
    state = form.get("state", "")
    decision = form.get("decision", "deny")
    if "requested_scope" in form:
        scope = " ".join(multi.get("approved_scopes") or [])
    else:
        scope = form.get("scope", "")
    clients, codes, _ = _store(request)
    client = clients.get(client_id)
    if client is None or redirect_uri not in client.redirect_uris:
        return JSONResponse(status_code=400, content={"error": "invalid_client"})
    try:
        principal = require_principal(request)
    except AppError:
        return JSONResponse(status_code=401, content={"error": "login_required"})
    if not has_role(principal.role, UserRole.ADMIN):
        return JSONResponse(status_code=403, content={"error": "access_denied"})

    if decision != "approve":
        params = {"error": "access_denied"}
        if state:
            params["state"] = state
        return RedirectResponse(f"{redirect_uri}?{urlencode(params)}", status_code=302)

    code = secrets.token_urlsafe(32)
    scopes = _filter_scopes(scope)
    codes[code] = _AuthCode(
        code=code,
        client_id=client_id,
        redirect_uri=redirect_uri,
        code_challenge=code_challenge,
        scopes=scopes,
        user_id=principal.user_id,
        expires_at=time.monotonic() + _CODE_TTL_SEC,
    )
    params = {"code": code}
    if state:
        params["state"] = state
    return RedirectResponse(f"{redirect_uri}?{urlencode(params)}", status_code=302)


@router.post("/oauth/token")
async def exchange_token(request: Request) -> JSONResponse:
    form = await _read_form(request)
    grant_type = form.get("grant_type", "")
    code = form.get("code", "")
    client_id = form.get("client_id", "")
    redirect_uri = form.get("redirect_uri", "")
    verifier = form.get("code_verifier", "")

    if grant_type != "authorization_code":
        return JSONResponse(status_code=400, content={"error": "unsupported_grant_type"})
    _, codes, _ = _store(request)
    entry = codes.pop(code, None)
    if entry is None or time.monotonic() > entry.expires_at:
        return JSONResponse(status_code=400, content={"error": "invalid_grant"})
    if entry.client_id != client_id or entry.redirect_uri != redirect_uri:
        return JSONResponse(status_code=400, content={"error": "invalid_grant"})
    if not verifier or not hmac.compare_digest(_pkce_s256(verifier), entry.code_challenge):
        return JSONResponse(status_code=400, content={"error": "invalid_grant"})

    raw_token = f"tao_oa_{secrets.token_urlsafe(32)}"
    expires_at = (datetime.now(UTC) + timedelta(hours=_TOKEN_TTL_HOURS)).isoformat()
    request.app.state.auth_repo.create_api_token(
        user_id=entry.user_id,
        name=f"oauth:{client_id[:16]}",
        token_prefix=raw_token[:12],
        token_hash=hash_token(raw_token),
        scopes=entry.scopes,
        expires_at=expires_at,
    )
    return JSONResponse(
        status_code=200,
        headers={"Cache-Control": "no-store"},
        content={
            "access_token": raw_token,
            "token_type": "Bearer",
            "expires_in": _TOKEN_TTL_HOURS * 3600,
            "scope": " ".join(entry.scopes),
        },
    )

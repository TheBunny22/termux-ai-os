"""Auth, bootstrap setup, session, and API token REST routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response

from app.api.dependencies import (
    SESSION_COOKIE_NAME,
    get_auth_service,
    get_client_ip,
    get_request_id,
    require_principal,
)
from app.schemas.auth import (
    ApiTokenResponse,
    AuthSessionResponse,
    ChangePasswordRequest,
    CreateApiTokenRequest,
    CreatedApiTokenResponse,
    LoginRequest,
    SessionSummary,
    SetupRequest,
    SetupStatusResponse,
    UserResponse,
)
from app.schemas.runs import WsTicketResponse
from app.services.principal import Principal

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/setup-status", response_model=SetupStatusResponse)
async def get_setup_status(request: Request) -> SetupStatusResponse:
    return SetupStatusResponse(needs_setup=get_auth_service(request).needs_setup())


@router.post("/setup", response_model=UserResponse, status_code=201)
async def setup_initial_admin(request: Request, payload: SetupRequest) -> UserResponse:
    return get_auth_service(request).setup_initial_admin(
        payload,
        ip_address=get_client_ip(request),
        request_id=get_request_id(request),
    )


@router.post("/login", response_model=AuthSessionResponse)
async def login(
    request: Request,
    response: Response,
    payload: LoginRequest,
) -> AuthSessionResponse:
    settings = request.app.state.settings
    user, raw_session, raw_csrf, _expires_at = get_auth_service(request).login(
        payload,
        user_agent=request.headers.get("user-agent"),
        ip_address=get_client_ip(request),
        request_id=get_request_id(request),
    )
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_session,
        httponly=True,
        samesite="strict",
        secure=bool(settings.cookie_secure),
        max_age=settings.session_ttl_hours * 3600,
        path="/",
    )
    response.set_cookie(
        key="tao_csrf",
        value=raw_csrf,
        httponly=False,
        samesite="strict",
        secure=bool(settings.cookie_secure),
        max_age=settings.session_ttl_hours * 3600,
        path="/",
    )
    return AuthSessionResponse(user=user, csrf_token=raw_csrf, auth_type="session")


@router.post("/logout", status_code=204)
async def logout(
    request: Request,
    response: Response,
    principal: Principal = Depends(require_principal),
) -> Response:
    get_auth_service(request).logout(principal)
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    response.delete_cookie(key="tao_csrf", path="/")
    response.status_code = 204
    return response


@router.get("/me", response_model=AuthSessionResponse)
async def get_me(
    request: Request,
    principal: Principal = Depends(require_principal),
) -> AuthSessionResponse:
    user = get_auth_service(request).get_user(principal.user_id)
    return AuthSessionResponse(
        user=user,
        csrf_token=None,
        auth_type=principal.auth_type,
    )


@router.post("/change-password", status_code=204)
async def change_password(
    request: Request,
    payload: ChangePasswordRequest,
    principal: Principal = Depends(require_principal),
) -> Response:
    get_auth_service(request).change_password(principal, payload)
    return Response(status_code=204)


@router.post("/ws-ticket", response_model=WsTicketResponse)
async def issue_ws_ticket(
    request: Request,
    principal: Principal = Depends(require_principal),
) -> WsTicketResponse:
    ticket, expires_in = request.app.state.ws_tickets.issue(principal)
    return WsTicketResponse(ticket=ticket, expires_in_sec=expires_in)


@router.get("/sessions", response_model=list[SessionSummary])
async def list_sessions(
    request: Request,
    principal: Principal = Depends(require_principal),
) -> list[SessionSummary]:
    return get_auth_service(request).list_sessions(principal)


@router.delete("/sessions/{session_id}", status_code=204)
async def revoke_session(
    request: Request,
    session_id: str,
    principal: Principal = Depends(require_principal),
) -> Response:
    get_auth_service(request).revoke_session(principal, session_id)
    return Response(status_code=204)


@router.get("/tokens", response_model=list[ApiTokenResponse])
async def list_tokens(
    request: Request,
    principal: Principal = Depends(require_principal),
) -> list[ApiTokenResponse]:
    return get_auth_service(request).list_api_tokens(principal)


@router.post("/tokens", response_model=CreatedApiTokenResponse, status_code=201)
async def create_token(
    request: Request,
    payload: CreateApiTokenRequest,
    principal: Principal = Depends(require_principal),
) -> CreatedApiTokenResponse:
    return get_auth_service(request).create_api_token(principal, payload)


@router.delete("/tokens/{token_id}", status_code=204)
async def revoke_token(
    request: Request,
    token_id: str,
    principal: Principal = Depends(require_principal),
) -> Response:
    get_auth_service(request).revoke_api_token(principal, token_id)
    return Response(status_code=204)

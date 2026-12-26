"""Authenticated WebSocket gateway with channel RBAC, heartbeat, and backpressure."""

from __future__ import annotations

import asyncio
import contextlib
import json
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.api.dependencies import SESSION_COOKIE_NAME
from app.api.ws.registry import WsConnectionRegistry
from app.domain.enums import UserRole
from app.events.bus import EventBus
from app.security.rbac import has_scope
from app.services.agent_service import AgentService
from app.services.auth_service import AuthService
from app.services.principal import Principal

router = APIRouter(tags=["websocket"])

_MAX_INBOUND_BYTES = 16 * 1024
_MAX_SUBSCRIPTIONS = 50


# Same scopes the matching REST reads require (system.py, agents.py, runs.py).
_STATIC_CHANNEL_SCOPES = {
    "overview": "settings:read",
    "system.metrics": "settings:read",
    "agents": "agents:read",
    "logs": "logs:read",
    "audit": "settings:control",
}


def _channel_scope(channel: str) -> str | None:
    """Scope a channel needs, or ``None`` when the channel name is not valid."""
    if channel in _STATIC_CHANNEL_SCOPES:
        return _STATIC_CHANNEL_SCOPES[channel]
    if channel.startswith("agent:") and len(channel) > 6:
        return "agents:read"
    if channel.startswith("run:") and len(channel) > 4:
        return "agents:read"
    return None


def _is_channel_allowed(channel: str, principal: Principal) -> bool:
    if channel == "audit" and principal.role != UserRole.ADMIN:
        return False
    scope = _channel_scope(channel)
    return scope is not None and has_scope(principal, scope)


def _authenticate_ws(websocket: WebSocket) -> Principal | None:
    auth_service: AuthService = websocket.app.state.auth_service
    ticket = websocket.query_params.get("ticket", "").strip()
    if ticket:
        principal: Principal | None = websocket.app.state.ws_tickets.consume(ticket)
        if principal is None:
            return None
        # Re-validate session/token status so revoked credentials cannot open WS via old ticket.
        if not auth_service.is_principal_still_active(principal):
            return None
        return principal

    origin = websocket.headers.get("origin")
    if origin:
        settings = websocket.app.state.settings
        allowed_origins = set(settings.cors_origin_list)
        host = websocket.headers.get("host", "")
        if host:
            allowed_origins.add(f"http://{host}")
            allowed_origins.add(f"https://{host}")
        if origin not in allowed_origins:
            return None

    session_token = websocket.cookies.get(SESSION_COOKIE_NAME)
    if not session_token:
        return None
    try:
        return auth_service.authenticate_session(
            session_token,
            ip_address=websocket.client.host if websocket.client else None,
            request_id=None,
        )
    except Exception:
        return None


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    principal = _authenticate_ws(websocket)
    if principal is None:
        await websocket.close(code=4401, reason="UNAUTHENTICATED")
        return

    ws_registry: WsConnectionRegistry = websocket.app.state.ws_registry
    if not ws_registry.can_accept(principal.user_id):
        await websocket.close(code=4429, reason="TOO_MANY_CONNECTIONS")
        return

    event_bus: EventBus = websocket.app.state.event_bus
    agent_service: AgentService = websocket.app.state.agent_service
    sub = event_bus.create_subscription()
    await websocket.accept()
    ws_registry.register(
        websocket,
        user_id=principal.user_id,
        session_id=principal.session_id,
        token_id=principal.token_id,
    )

    allowed_list = sorted(c for c in _STATIC_CHANNEL_SCOPES if _is_channel_allowed(c, principal))
    await websocket.send_json(
        {
            "type": "connection.ready",
            "connection_id": sub.id,
            "role": principal.role.value,
            "channels": allowed_list,
        }
    )

    async def sender_loop() -> None:
        try:
            while True:
                event = await sub.queue.get()
                if sub.overflowed:
                    await websocket.close(code=4408, reason="SLOW_CONSUMER")
                    return
                await websocket.send_json(event.to_envelope())
        except (asyncio.CancelledError, WebSocketDisconnect, RuntimeError):
            return

    sender_task = asyncio.create_task(sender_loop())
    try:
        while True:
            raw = await websocket.receive_text()
            if len(raw.encode("utf-8")) > _MAX_INBOUND_BYTES:
                await websocket.send_json(
                    {"type": "error", "code": "FRAME_TOO_LARGE", "message": "Max 16 KB frame."}
                )
                continue
            try:
                msg: Any = json.loads(raw)
            except json.JSONDecodeError:
                await websocket.send_json(
                    {"type": "error", "code": "PARSE_ERROR", "message": "Invalid JSON frame."}
                )
                continue
            if not isinstance(msg, dict):
                continue

            frame_type = str(msg.get("type", ""))
            if frame_type == "ping":
                await websocket.send_json({"type": "pong", "ts": msg.get("ts")})
            elif frame_type == "subscribe":
                requested = msg.get("channels", [])
                if not isinstance(requested, list):
                    continue
                accepted: list[str] = []
                denied: list[str] = []
                for ch in requested:
                    if not isinstance(ch, str):
                        continue
                    if len(sub.channels) + len(accepted) >= _MAX_SUBSCRIPTIONS:
                        denied.append(ch)
                    elif _is_channel_allowed(ch, principal) and agent_service.can_watch(
                        principal, ch
                    ):
                        accepted.append(ch)
                    else:
                        denied.append(ch)
                event_bus.subscribe(sub, accepted)
                await websocket.send_json(
                    {"type": "subscribed", "channels": accepted, "denied": denied}
                )
            elif frame_type == "unsubscribe":
                requested = msg.get("channels", [])
                if isinstance(requested, list):
                    event_bus.unsubscribe(sub, [str(c) for c in requested])
                    await websocket.send_json({"type": "unsubscribed", "channels": requested})
    except WebSocketDisconnect:
        pass
    finally:
        sender_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await sender_task
        ws_registry.unregister(websocket)
        event_bus.remove_subscription(sub)

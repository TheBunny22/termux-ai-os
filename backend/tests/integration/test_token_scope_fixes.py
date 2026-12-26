"""Regression tests for API token scope findings B1 (minting), B2 (fail closed), B3 (WS)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.domain.enums import UserRole
from app.domain.errors import AppError
from app.main import create_app
from app.security.rbac import DOCUMENTED_TOKEN_SCOPES, has_scope, require_scope
from app.services.principal import Principal
from tests.integration.test_security_audit_fixes import _settings, _setup_admin


def _make_token(client: TestClient, headers: dict[str, str], scopes: list[str]) -> str:
    made = client.post(
        "/api/v1/auth/tokens", json={"name": "tok", "scopes": scopes}, headers=headers
    )
    assert made.status_code == 201, made.text
    return str(made.json()["secret_once"])


def test_b1_token_cannot_mint_scopes_it_lacks(tmp_path: Path) -> None:
    with TestClient(create_app(_settings(tmp_path))) as client:
        csrf = _setup_admin(client)
        logs_only = _make_token(client, csrf, ["logs:read"])
        client.cookies.clear()  # act as the token alone, not the admin session
        bearer = {"Authorization": f"Bearer {logs_only}"}

        escalate = client.post(
            "/api/v1/auth/tokens",
            json={"name": "all", "scopes": sorted(DOCUMENTED_TOKEN_SCOPES)},
            headers=bearer,
        )
        assert escalate.status_code == 403
        one_more = client.post(
            "/api/v1/auth/tokens",
            json={"name": "more", "scopes": ["logs:read", "settings:control"]},
            headers=bearer,
        )
        assert one_more.status_code == 403

        # Narrowing (same or fewer scopes) is still allowed.
        same = client.post(
            "/api/v1/auth/tokens", json={"name": "same", "scopes": ["logs:read"]}, headers=bearer
        )
        assert same.status_code == 201


def test_b1_session_admin_can_still_mint_any_scope(tmp_path: Path) -> None:
    with TestClient(create_app(_settings(tmp_path))) as client:
        csrf = _setup_admin(client)
        _make_token(client, csrf, sorted(DOCUMENTED_TOKEN_SCOPES))


def _principal(auth_type: str, scopes: list[str] | None) -> Principal:
    return Principal(
        user_id="u1", username="admin", role=UserRole.ADMIN, auth_type=auth_type, scopes=scopes
    )


def test_b2_scope_check_fails_closed() -> None:
    # Session logins keep role-based access without token scopes.
    assert has_scope(_principal("session", None), "settings:control")
    require_scope(_principal("session", None), "settings:control")
    # A token whose scopes are missing (None) must not pass as "everything".
    assert not has_scope(_principal("api_token", None), "logs:read")
    with pytest.raises(AppError):
        require_scope(_principal("api_token", None), "logs:read")
    # Unknown auth types fail closed too.
    assert not has_scope(_principal("other", None), "logs:read")
    assert has_scope(_principal("api_token", ["logs:read"]), "logs:read")
    assert not has_scope(_principal("api_token", ["logs:read"]), "agents:read")


def _ws_ack(client: TestClient, token: str, channels: list[str]) -> dict[str, object]:
    ticket = client.post("/api/v1/auth/ws-ticket", headers={"Authorization": f"Bearer {token}"})
    assert ticket.status_code == 200, ticket.text
    with client.websocket_connect(f"/api/v1/ws?ticket={ticket.json()['ticket']}") as ws:
        ready = ws.receive_json()
        ws.send_json({"type": "subscribe", "channels": channels})
        ack = ws.receive_json()
        ack["ready_channels"] = ready["channels"]
        return dict(ack)


def test_b3_ws_channels_require_matching_scope(tmp_path: Path) -> None:
    every = ["logs", "agents", "agent:abc", "run:abc", "overview", "system.metrics", "audit"]
    with TestClient(create_app(_settings(tmp_path))) as client:
        csrf = _setup_admin(client)
        settings_only = _make_token(client, csrf, ["settings:read"])
        agents_only = _make_token(client, csrf, ["agents:read"])
        logs_only = _make_token(client, csrf, ["logs:read"])
        client.cookies.clear()

        ack = _ws_ack(client, settings_only, every)
        assert ack["channels"] == ["overview", "system.metrics"]
        assert ack["ready_channels"] == ["overview", "system.metrics"]

        ack = _ws_ack(client, agents_only, every)
        assert ack["channels"] == ["agents", "agent:abc", "run:abc"]

        ack = _ws_ack(client, logs_only, every)
        assert ack["channels"] == ["logs"]
        assert "audit" in ack["denied"]  # type: ignore[operator]

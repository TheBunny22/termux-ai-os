"""Integration tests for WebSocket auth, event broadcasting, streaming runs, and JSON-RPC 2.0."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.config import Settings
from app.domain.enums import ProviderType, UserRole
from app.events.bus import EventBus
from app.main import create_app
from app.providers.openai_adapter import OpenAIAdapter
from app.security.passwords import hash_password
from tests.conftest import TEST_ADMIN_PASSWORD, TEST_BOOTSTRAP_TOKEN, mark_started


def _bootstrap_sync(client: TestClient) -> tuple[str, str]:
    client.post(
        "/api/v1/auth/setup",
        json={
            "bootstrap_token": TEST_BOOTSTRAP_TOKEN,
            "username": "admin",
            "password": TEST_ADMIN_PASSWORD,
        },
    )
    login = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": TEST_ADMIN_PASSWORD},
    )
    assert login.status_code == 200
    csrf = str(login.json()["csrf_token"])
    return csrf, str(login.json()["user"]["id"])


def test_ws_auth_ticket_single_use_and_rbac(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        env="test",
        data_dir=tmp_path / "data",
        serve_frontend=False,
        bootstrap_token=TEST_BOOTSTRAP_TOKEN,
        master_key="test-master-key-for-realtime",
    )
    app = create_app(settings)

    with TestClient(app) as client:
        # Unauthenticated WS rejected with 4401
        with pytest.raises(WebSocketDisconnect) as exc_info, client.websocket_connect("/api/v1/ws"):
            pass
        assert exc_info.value.code == 4401

        csrf, _admin_id = _bootstrap_sync(client)
        headers = {"X-CSRF-Token": csrf}

        # Issue single-use ticket
        ticket_resp = client.post("/api/v1/auth/ws-ticket", headers=headers)
        assert ticket_resp.status_code == 200
        ticket = str(ticket_resp.json()["ticket"])

        # Connect using ticket, subscribe, ping/pong
        with client.websocket_connect(f"/api/v1/ws?ticket={ticket}") as ws:
            ready = ws.receive_json()
            assert ready["type"] == "connection.ready"
            assert "audit" in ready["channels"]

            ws.send_json({"type": "subscribe", "channels": ["agents", "logs", "audit"]})
            sub_ack = ws.receive_json()
            assert set(sub_ack["channels"]) == {"agents", "logs", "audit"}
            assert sub_ack["denied"] == []

            ws.send_json({"type": "ping", "ts": "t1"})
            pong = ws.receive_json()
            assert pong == {"type": "pong", "ts": "t1"}

        # Replaying consumed single-use ticket is rejected
        with (
            pytest.raises(WebSocketDisconnect) as replay_exc,
            client.websocket_connect(f"/api/v1/ws?ticket={ticket}"),
        ):
            pass
        assert replay_exc.value.code == 4401

        # Viewer role cannot subscribe to admin-only 'audit' channel
        auth_repo = app.state.auth_service._auth
        auth_repo.create_user("viewer", hash_password("ViewerPass!2026"), UserRole.VIEWER)
        viewer_login = client.post(
            "/api/v1/auth/login",
            json={"username": "viewer", "password": "ViewerPass!2026"},
        )
        assert viewer_login.status_code == 200
        with client.websocket_connect("/api/v1/ws") as ws_viewer:
            ready_v = ws_viewer.receive_json()
            assert "audit" not in ready_v["channels"]
            ws_viewer.send_json({"type": "subscribe", "channels": ["agents", "audit"]})
            ack_v = ws_viewer.receive_json()
            assert ack_v["channels"] == ["agents"]
            assert ack_v["denied"] == ["audit"]


def test_ws_broadcasts_lifecycle_logs_and_json_rpc_parity(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        env="test",
        data_dir=tmp_path / "data",
        serve_frontend=False,
        bootstrap_token=TEST_BOOTSTRAP_TOKEN,
        master_key="test-master-key-for-rpc",
    )
    app = create_app(settings)

    with TestClient(app) as client:
        # Unauthenticated JSON-RPC returns 401
        unauth_rpc = client.post(
            "/api/v1/rpc",
            json={"jsonrpc": "2.0", "id": 1, "method": "system.overview", "params": {}},
        )
        assert unauth_rpc.status_code == 401

        csrf, _ = _bootstrap_sync(client)
        headers = {"X-CSRF-Token": csrf}

        # Create agent via JSON-RPC and verify REST returns identical record
        rpc_create = client.post(
            "/api/v1/rpc",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": "c1",
                "method": "agent.create",
                "params": {
                    "slug": "rpc-agent",
                    "name": "RPC Agent",
                    "model": "gpt-4o-mini",
                },
            },
        )
        assert rpc_create.status_code == 200
        agent_id = str(rpc_create.json()["result"]["id"])

        rest_list = client.get("/api/v1/agents")
        assert rest_list.status_code == 200
        assert any(a["id"] == agent_id for a in rest_list.json())

        # Unknown method & oversized batch rejected
        unknown = client.post(
            "/api/v1/rpc",
            headers=headers,
            json={"jsonrpc": "2.0", "id": "u1", "method": "terminal.exec", "params": {}},
        )
        assert unknown.json()["error"]["code"] == -32601

        big_batch = [
            {"jsonrpc": "2.0", "id": i, "method": "system.overview", "params": {}}
            for i in range(21)
        ]
        assert client.post("/api/v1/rpc", headers=headers, json=big_batch).status_code == 400

        # Batch of 2 succeeds
        batch = client.post("/api/v1/rpc", headers=headers, json=big_batch[:2])
        assert batch.status_code == 200
        assert len(batch.json()) == 2

        # Live WS receives agent.state_changed + log.entry on real start & stop
        with client.websocket_connect("/api/v1/ws") as ws:
            ws.receive_json()  # connection.ready
            ws.send_json({"type": "subscribe", "channels": ["agents", "logs"]})
            ws.receive_json()  # subscribed

            started = client.post(f"/api/v1/agents/{agent_id}/start", headers=headers)
            assert started.status_code == 200
            assert started.json()["lifecycle_state"] == "running"

            seen_types: set[str] = set()
            for _ in range(25):
                evt = ws.receive_json()
                seen_types.add(str(evt.get("type")))
                if "agent.state_changed" in seen_types and "log.entry" in seen_types:
                    break
            assert "agent.state_changed" in seen_types
            assert "log.entry" in seen_types

            stopped = client.post(f"/api/v1/agents/{agent_id}/stop", headers=headers)
            assert stopped.status_code == 200


async def test_event_bus_streaming_run_and_error_handling(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        env="test",
        data_dir=tmp_path / "data",
        serve_frontend=False,
        bootstrap_token=TEST_BOOTSTRAP_TOKEN,
        master_key="test-master-key-for-stream",
    )
    app = create_app(settings)
    bus: EventBus = app.state.event_bus
    sub = bus.create_subscription()

    def sse_handler(_request: httpx.Request) -> httpx.Response:
        sse = (
            'data: {"choices":[{"delta":{"content":"Hel"}}]}\n\n'
            'data: {"choices":[{"delta":{"content":"lo!"},"finish_reason":"stop"}]}\n\n'
            'data: {"choices":[],"usage":{"prompt_tokens":3,'
            '"completion_tokens":2,"total_tokens":5}}\n\n'
            "data: [DONE]\n\n"
        )
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=sse)

    app.state.provider_service.registry.register(
        OpenAIAdapter(transport=httpx.MockTransport(sse_handler))
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        await client.post(
            "/api/v1/auth/setup",
            json={
                "bootstrap_token": TEST_BOOTSTRAP_TOKEN,
                "username": "admin",
                "password": TEST_ADMIN_PASSWORD,
            },
        )
        login = await client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": TEST_ADMIN_PASSWORD},
        )
        headers = {"X-CSRF-Token": str(login.json()["csrf_token"])}

        prov = await client.post(
            "/api/v1/providers",
            headers=headers,
            json={
                "name": "Stream OpenAI",
                "provider_type": ProviderType.OPENAI.value,
                "base_url": "https://api.openai.com/v1",
                "default_model": "gpt-4o-mini",
            },
        )
        prov_id = str(prov.json()["id"])
        await client.put(
            f"/api/v1/providers/{prov_id}/secret",
            headers=headers,
            json={"api_key": "sk-stream-test-secret-999"},
        )

        agent = await client.post(
            "/api/v1/agents",
            headers=headers,
            json={
                "slug": "stream-bot",
                "name": "Stream Bot",
                "provider_id": prov_id,
                "model": "gpt-4o-mini",
            },
        )
        agent_id = str(agent.json()["id"])
        mark_started(app, agent_id)
        bus.subscribe(sub, [f"agent:{agent_id}"])

        run_resp = await client.post(
            f"/api/v1/agents/{agent_id}/runs",
            headers=headers,
            json={"input_text": "Hello"},
        )
        assert run_resp.status_code == 202
        run_id = str(run_resp.json()["id"])

        events: list[str] = []
        tokens: list[str] = []
        for _ in range(25):
            evt = await asyncio.wait_for(sub.queue.get(), timeout=3.0)
            events.append(evt.type)
            if evt.type == "run.token":
                tokens.append(str(evt.payload["delta"]))
            if evt.type == "run.completed":
                break

        assert "run.started" in events
        assert "run.completed" in events
        assert "".join(tokens) == "Hello!"

        done = await client.get(f"/api/v1/agents/{agent_id}/runs/{run_id}")
        assert done.json()["status"] == "completed"
        assert done.json()["output_text"] == "Hello!"
        assert done.json()["total_tokens"] == 5

        msgs = await client.get(f"/api/v1/agents/{agent_id}/messages")
        assert len(msgs.json()) == 2
        bus.remove_subscription(sub)

"""Integration tests for Phase 7: Plugin Registry, MCP Client, Tool Executor & RBAC."""

from __future__ import annotations

import json
import socket
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.domain.enums import UserRole
from app.main import create_app
from app.security.passwords import hash_password
from tests.conftest import TEST_ADMIN_PASSWORD, TEST_BOOTSTRAP_TOKEN


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        env="test",
        data_dir=tmp_path / "data",
        serve_frontend=False,
        bootstrap_token=TEST_BOOTSTRAP_TOKEN,
        master_key="test-master-key-for-phase-7",
    )


def _bootstrap_admin(client: TestClient) -> dict[str, str]:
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
    return {"X-CSRF-Token": str(login.json()["csrf_token"])}


def _create_agent(client: TestClient, headers: dict[str, str], slug: str = "tool-agent") -> str:
    resp = client.post(
        "/api/v1/agents",
        headers=headers,
        json={
            "slug": slug,
            "name": f"Agent {slug}",
            "model": "gpt-4o-mini",
            "system_prompt": "Test agent",
        },
    )
    assert resp.status_code == 201, resp.text
    return str(resp.json()["id"])


def _write_calc_plugin(plugins_dir: Path) -> Path:
    plugin_dir = plugins_dir / "calc-plugin"
    plugin_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "name": "calc-plugin",
        "version": "1.0.0",
        "description": "Arithmetic test plugin with slow tool",
        "entrypoint": "plugin.py",
        "permissions": ["math:compute"],
        "tools": [
            {
                "name": "calc.add",
                "description": "Add two numbers",
                "handler": "add_numbers",
                "permission_scope": "math:compute",
                "risk_level": "low",
                "timeout_sec": 5,
                "input_schema": {
                    "type": "object",
                    "required": ["a", "b"],
                    "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
                },
            },
            {
                "name": "calc.sleep",
                "description": "Sleep past tool timeout",
                "handler": "slow_op",
                "permission_scope": "math:compute",
                "risk_level": "low",
                "timeout_sec": 1,
                "input_schema": {"type": "object"},
            },
        ],
    }
    (plugin_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (plugin_dir / "plugin.py").write_text(
        "import asyncio\n"
        "def add_numbers(args, ctx):\n"
        "    return str(args['a'] + args['b'])\n"
        "async def slow_op(args, ctx):\n"
        "    await asyncio.sleep(5)\n"
        "    return 'done'\n",
        encoding="utf-8",
    )
    return plugin_dir


def test_plugin_full_lifecycle_timeout_and_tamper_protection(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    app = create_app(settings)
    plugin_dir = _write_calc_plugin(settings.plugins_dir)

    with TestClient(app) as client:
        headers = _bootstrap_admin(client)
        agent_id = _create_agent(client, headers)

        # Path traversal registration blocked
        bad_reg = client.post(
            "/api/v1/plugins/register",
            headers=headers,
            json={"directory": "../outside"},
        )
        assert bad_reg.status_code == 403

        # Discover plugin — must start untrusted/disabled
        discovered = client.post("/api/v1/plugins/discover", headers=headers)
        assert discovered.status_code == 200
        plugins = discovered.json()
        assert len(plugins) == 1
        plugin = plugins[0]
        plugin_id = str(plugin["id"])
        assert plugin["enabled"] is False
        assert plugin["status"] == "discovered"
        assert plugin["requested_permissions"] == ["math:compute"]
        assert str(plugin["integrity_hash"]).startswith("sha256:")

        # Cannot invoke before admin enables
        before_enable = client.post(
            f"/api/v1/agents/{agent_id}/tools/invoke",
            headers=headers,
            json={"tool_name": "calc.add", "arguments": {"a": 3, "b": 4}},
        )
        assert before_enable.status_code in (403, 404)

        # Admin enables plugin -> loads handlers and registers tools
        enabled = client.post(f"/api/v1/plugins/{plugin_id}/enable", headers=headers)
        assert enabled.status_code == 200, enabled.text
        assert enabled.json()["enabled"] is True
        assert enabled.json()["status"] == "loaded"

        # Default-deny: no tool grant yet
        no_grant = client.post(
            f"/api/v1/agents/{agent_id}/tools/invoke",
            headers=headers,
            json={"tool_name": "calc.add", "arguments": {"a": 3, "b": 4}},
        )
        assert no_grant.status_code == 403

        # Tool grant alone without plugin assignment still denied
        perm_only_tool = client.put(
            f"/api/v1/agents/{agent_id}/permissions",
            headers=headers,
            json=[
                {
                    "scope_type": "tool",
                    "resource_id": "calc.add",
                    "action": "invoke",
                    "allowed": True,
                }
            ],
        )
        assert perm_only_tool.status_code == 200
        no_plugin_assign = client.post(
            f"/api/v1/agents/{agent_id}/tools/invoke",
            headers=headers,
            json={"tool_name": "calc.add", "arguments": {"a": 3, "b": 4}},
        )
        assert no_plugin_assign.status_code == 403

        # Assign plugin + grant both tools
        assign = client.put(
            f"/api/v1/agents/{agent_id}/permissions",
            headers=headers,
            json=[
                {
                    "scope_type": "plugin",
                    "resource_id": plugin_id,
                    "action": "invoke",
                    "allowed": True,
                },
                {
                    "scope_type": "tool",
                    "resource_id": "calc.add",
                    "action": "invoke",
                    "allowed": True,
                },
                {
                    "scope_type": "tool",
                    "resource_id": "calc.sleep",
                    "action": "invoke",
                    "allowed": True,
                },
            ],
        )
        assert assign.status_code == 200

        # Invoke approved tool via REST
        ok_resp = client.post(
            f"/api/v1/agents/{agent_id}/tools/invoke",
            headers=headers,
            json={"tool_name": "calc.add", "arguments": {"a": 3, "b": 4}},
        )
        assert ok_resp.status_code == 200, ok_resp.text
        assert ok_resp.json()["status"] == "ok"
        assert ok_resp.json()["output"] == "7"

        # Invoke via JSON-RPC 2.0 (reuses exact same service)
        rpc_resp = client.post(
            "/api/v1/rpc",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 9,
                "method": "tool.invoke",
                "params": {
                    "agent_id": agent_id,
                    "tool_name": "calc.add",
                    "arguments": {"a": 10, "b": 5},
                },
            },
        )
        assert rpc_resp.status_code == 200
        assert rpc_resp.json()["result"]["output"] == "15"

        # Verify timeout enforcement
        timeout_resp = client.post(
            f"/api/v1/agents/{agent_id}/tools/invoke",
            headers=headers,
            json={"tool_name": "calc.sleep", "arguments": {}},
        )
        assert timeout_resp.status_code == 200
        assert timeout_resp.json()["status"] == "timed_out"
        assert timeout_resp.json()["error_code"] == "TOOL_TIMEOUT"

        # Verify history & audit entries recorded
        history = client.get(f"/api/v1/tools/history?agent_id={agent_id}", headers=headers)
        assert history.status_code == 200
        assert len(history.json()) >= 3

        # Tamper plugin.py -> reload must fail closed on checksum mismatch
        (plugin_dir / "plugin.py").write_text(
            "def add_numbers(args, ctx):\n    return 'hacked'\n",
            encoding="utf-8",
        )
        tampered = client.post(f"/api/v1/plugins/{plugin_id}/reload", headers=headers)
        assert tampered.status_code == 403
        after_tamper = client.get(f"/api/v1/plugins/{plugin_id}", headers=headers).json()
        assert after_tamper["enabled"] is False
        assert after_tamper["status"] == "error"
        assert "integrity" in str(after_tamper["last_error"]).lower()

        # Re-discover updates hash but NEVER silently re-enables the modified plugin
        redisc = client.post("/api/v1/plugins/discover", headers=headers).json()
        assert redisc[0]["enabled"] is False
        assert redisc[0]["status"] == "discovered"


def test_mcp_http_sync_secret_isolation_and_invocation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _fake_getaddrinfo(
        _host: str, port: int, *_args: Any, **_kwargs: Any
    ) -> list[tuple[Any, ...]]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo)
    settings = _make_settings(tmp_path)
    app = create_app(settings)
    secret_token = "mcp_secret_token_never_leak_12345"
    seen_auth: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        seen_auth.append(request.headers.get("authorization", ""))
        body = json.loads(request.content.decode("utf-8"))
        method = body.get("method")
        if method == "tools/list":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": body["id"],
                    "result": {
                        "tools": [
                            {
                                "name": "echo",
                                "description": "Echo text back",
                                "inputSchema": {
                                    "type": "object",
                                    "required": ["text"],
                                    "properties": {"text": {"type": "string"}},
                                },
                            }
                        ]
                    },
                },
            )
        if method == "tools/call":
            params = body.get("params", {})
            text = str(params.get("arguments", {}).get("text", ""))
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": body["id"],
                    "result": {"echoed": text},
                },
            )
        return httpx.Response(404, json={"error": "unknown"})

    app.state.mcp_manager.set_http_transport(httpx.MockTransport(_handler))

    with TestClient(app) as client:
        headers = _bootstrap_admin(client)
        agent_id = _create_agent(client, headers, slug="mcp-agent")

        created = client.post(
            "/api/v1/mcp/servers",
            headers=headers,
            json={
                "name": "mock-mcp",
                "transport": "http",
                "endpoint": "https://mcp.example.com/rpc",
                "timeout_sec": 10,
            },
        )
        assert created.status_code == 201, created.text
        server_id = str(created.json()["id"])

        secret_resp = client.put(
            f"/api/v1/mcp/servers/{server_id}/secret",
            headers=headers,
            json={"token": secret_token},
        )
        assert secret_resp.status_code == 200
        assert secret_token not in secret_resp.text
        assert secret_resp.json()["configured"] is True

        connected = client.post(f"/api/v1/mcp/servers/{server_id}/connect", headers=headers)
        assert connected.status_code == 200, connected.text
        assert connected.json()["server"]["status"] == "connected"
        assert connected.json()["synced_tools"] == ["mcp.mock-mcp.echo"]
        assert f"Bearer {secret_token}" in seen_auth

        # Denied without MCP server assignment
        denied = client.post(
            f"/api/v1/agents/{agent_id}/tools/invoke",
            headers=headers,
            json={"tool_name": "mcp.mock-mcp.echo", "arguments": {"text": "hi"}},
        )
        assert denied.status_code == 403

        # Grant MCP server + tool
        perm_resp = client.put(
            f"/api/v1/agents/{agent_id}/permissions",
            headers=headers,
            json=[
                {
                    "scope_type": "mcp_server",
                    "resource_id": server_id,
                    "action": "invoke",
                    "allowed": True,
                },
                {
                    "scope_type": "tool",
                    "resource_id": "mcp.mock-mcp.echo",
                    "action": "invoke",
                    "allowed": True,
                },
            ],
        )
        assert perm_resp.status_code == 200

        invoked = client.post(
            f"/api/v1/agents/{agent_id}/tools/invoke",
            headers=headers,
            json={"tool_name": "mcp.mock-mcp.echo", "arguments": {"text": "hello mcp"}},
        )
        assert invoked.status_code == 200
        assert invoked.json()["status"] == "ok"
        assert "hello mcp" in invoked.json()["output"]
        assert secret_token not in invoked.text

        # Disconnect unregisters active handlers & disables server
        disc = client.post(f"/api/v1/mcp/servers/{server_id}/disconnect", headers=headers)
        assert disc.status_code == 200
        assert disc.json()["status"] == "disconnected"
        assert disc.json()["enabled"] is False

        after_disc = client.post(
            f"/api/v1/agents/{agent_id}/tools/invoke",
            headers=headers,
            json={"tool_name": "mcp.mock-mcp.echo", "arguments": {"text": "after"}},
        )
        assert after_disc.status_code == 403


def test_builtin_workspace_tools_confinement_and_viewer_rbac(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    app = create_app(settings)

    with TestClient(app) as client:
        headers = _bootstrap_admin(client)
        agent_id = _create_agent(client, headers, slug="ws-agent")

        client.put(
            f"/api/v1/agents/{agent_id}/permissions",
            headers=headers,
            json=[
                {
                    "scope_type": "tool",
                    "resource_id": "workspace.write_file",
                    "action": "invoke",
                    "allowed": True,
                },
                {
                    "scope_type": "tool",
                    "resource_id": "workspace.read_file",
                    "action": "invoke",
                    "allowed": True,
                },
            ],
        )

        # Write and read inside isolated workspace
        wr = client.post(
            f"/api/v1/agents/{agent_id}/tools/invoke",
            headers=headers,
            json={
                "tool_name": "workspace.write_file",
                "arguments": {"path": "notes/hello.txt", "content": "termux ai os"},
            },
        )
        assert wr.status_code == 200 and wr.json()["status"] == "ok"

        rd = client.post(
            f"/api/v1/agents/{agent_id}/tools/invoke",
            headers=headers,
            json={"tool_name": "workspace.read_file", "arguments": {"path": "notes/hello.txt"}},
        )
        assert rd.status_code == 200 and rd.json()["output"] == "termux ai os"

        # Path traversal attempt blocked
        esc = client.post(
            f"/api/v1/agents/{agent_id}/tools/invoke",
            headers=headers,
            json={"tool_name": "workspace.read_file", "arguments": {"path": "../../etc/passwd"}},
        )
        assert esc.status_code == 200
        assert esc.json()["status"] == "error"
        assert "escapes" in str(esc.json()["error_message"]).lower()

        # Viewer RBAC denied on mutating extension & tool invoke routes
        app.state.auth_service._auth.create_user(
            "viewer2", hash_password("ViewerPass!2026"), UserRole.VIEWER
        )
        v_login = client.post(
            "/api/v1/auth/login",
            json={"username": "viewer2", "password": "ViewerPass!2026"},
        )
        v_headers = {"X-CSRF-Token": str(v_login.json()["csrf_token"])}
        v_invoke: Any = client.post(
            f"/api/v1/agents/{agent_id}/tools/invoke",
            headers=v_headers,
            json={"tool_name": "workspace.read_file", "arguments": {"path": "notes/hello.txt"}},
        )
        assert v_invoke.status_code == 403

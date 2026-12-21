"""Integration and security tests for the inbound Streamable HTTP MCP server."""

from __future__ import annotations

from pathlib import Path

from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.main import create_app
from tests.conftest import TEST_ADMIN_PASSWORD, TEST_BOOTSTRAP_TOKEN


def _mcp_settings(tmp_path: Path, **overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "_env_file": None,
        "env": "test",
        "host": "127.0.0.1",
        "port": 8000,
        "data_dir": tmp_path / "data",
        "serve_frontend": False,
        "bootstrap_token": TEST_BOOTSTRAP_TOKEN,
        "master_key": "test-master-key-for-unit-tests-only",
        "mcp_server_enabled": True,
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


async def _bootstrap_and_create_token(client: AsyncClient, scopes: list[str]) -> str:
    setup = await client.post(
        "/api/v1/auth/setup",
        json={
            "bootstrap_token": TEST_BOOTSTRAP_TOKEN,
            "username": "admin",
            "password": TEST_ADMIN_PASSWORD,
        },
    )
    assert setup.status_code == 201
    login = await client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": TEST_ADMIN_PASSWORD},
    )
    assert login.status_code == 200
    csrf = str(login.json()["csrf_token"])
    tok = await client.post(
        "/api/v1/auth/tokens",
        headers={"X-CSRF-Token": csrf},
        json={"name": "mcp-client", "scopes": scopes},
    )
    assert tok.status_code == 201
    return str(tok.json()["secret_once"])


async def test_mcp_disabled_by_default(tmp_path: Path) -> None:
    app = create_app(_mcp_settings(tmp_path, mcp_server_enabled=False))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c:
        resp = await c.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "server/discover"},
        )
        assert resp.status_code == 404


async def test_mcp_requires_auth_and_rejects_untrusted_origin(tmp_path: Path) -> None:
    app = create_app(_mcp_settings(tmp_path))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c:
        # Unauthenticated -> 401 with WWW-Authenticate
        unauth = await c.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "server/discover"},
        )
        assert unauth.status_code == 401
        assert "bearer" in unauth.headers.get("www-authenticate", "").lower()

        # Untrusted browser Origin -> 403
        bad_origin = await c.post(
            "/mcp",
            headers={"Origin": "https://evil.example"},
            json={"jsonrpc": "2.0", "id": 2, "method": "server/discover"},
        )
        assert bad_origin.status_code == 403

        # GET/DELETE -> 405 Method Not Allowed
        get_resp = await c.get("/mcp")
        assert get_resp.status_code == 405
        assert get_resp.headers.get("allow") == "POST"


async def test_mcp_discover_initialize_and_version_check(tmp_path: Path) -> None:
    app = create_app(_mcp_settings(tmp_path))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c:
        token = await _bootstrap_and_create_token(c, ["settings:read"])
        headers = {"Authorization": f"Bearer {token}"}

        # 2026-07-28 stateless discovery
        disc = await c.post(
            "/mcp",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": "d1",
                "method": "server/discover",
                "params": {"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28"}},
            },
        )
        assert disc.status_code == 200
        res = disc.json()["result"]
        assert "2026-07-28" in res["supportedVersions"]
        assert "2025-11-25" in res["supportedVersions"]
        assert res["cacheScope"] == "private"

        # 2025-11-25 initialize handshake
        init = await c.post(
            "/mcp",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": "i1",
                "method": "initialize",
                "params": {"protocolVersion": "2025-11-25"},
            },
        )
        assert init.status_code == 200
        assert init.json()["result"]["protocolVersion"] == "2025-11-25"

        # Unsupported version -> -32022
        bad_ver = await c.post(
            "/mcp",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": "v1",
                "method": "initialize",
                "params": {"protocolVersion": "1999-01-01"},
            },
        )
        assert bad_ver.status_code == 200
        assert bad_ver.json()["error"]["code"] == -32022

        # Batch requests rejected per MCP 2025-06-18+
        batch = await c.post("/mcp", headers=headers, json=[])
        assert batch.status_code == 400


async def test_mcp_scope_filtering_validation_and_audit(tmp_path: Path) -> None:
    app = create_app(_mcp_settings(tmp_path))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c:
        # Token scoped strictly to agents:read + settings:read
        token = await _bootstrap_and_create_token(c, ["agents:read", "settings:read"])
        headers = {"Authorization": f"Bearer {token}"}

        listed = await c.post(
            "/mcp",
            headers=headers,
            json={"jsonrpc": "2.0", "id": "l1", "method": "tools/list"},
        )
        assert listed.status_code == 200
        names = {t["name"] for t in listed.json()["result"]["tools"]}
        assert "system_overview" in names
        assert "agents_list" in names
        assert "ponytail_status" in names
        # Disallowed scopes and mutations must not appear
        assert "logs_query" not in names
        assert "providers_list" not in names
        assert "agent_delete" not in names
        assert "terminal_exec" not in names

        # Happy-path tool call
        ov = await c.post(
            "/mcp",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": "c1",
                "method": "tools/call",
                "params": {"name": "system_overview", "arguments": {}},
            },
        )
        assert ov.status_code == 200
        assert ov.json()["result"]["isError"] is False
        assert "agents_total" in ov.json()["result"]["structuredContent"]

        # Ponytail preset reports accurately that it is NOT an MCP server
        pt = await c.post(
            "/mcp",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": "c2",
                "method": "tools/call",
                "params": {"name": "ponytail_status", "arguments": {"level": "full"}},
            },
        )
        assert pt.status_code == 200
        assert pt.json()["result"]["structuredContent"]["is_mcp_server"] is False

        # Denied scope -> -32002
        denied = await c.post(
            "/mcp",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": "c3",
                "method": "tools/call",
                "params": {"name": "logs_query", "arguments": {}},
            },
        )
        assert denied.status_code == 200
        assert denied.json()["error"]["code"] == -32002

        # Unknown argument rejected -> -32602
        bad_arg = await c.post(
            "/mcp",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": "c4",
                "method": "tools/call",
                "params": {"name": "agents_list", "arguments": {"shell_cmd": "whoami"}},
            },
        )
        assert bad_arg.status_code == 200
        assert bad_arg.json()["error"]["code"] == -32602

        # Verify audit entries were recorded via SystemService
        audit = await c.get("/api/v1/audit?limit=20")
        assert audit.status_code == 200
        actions = [entry["action"] for entry in audit.json()]
        assert "mcp.tool_called" in actions
        assert "mcp.tool_denied" in actions


async def test_mcp_rate_limit(tmp_path: Path) -> None:
    app = create_app(_mcp_settings(tmp_path, mcp_rate_limit_per_min=5))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c:
        token = await _bootstrap_and_create_token(c, ["settings:read"])
        headers = {"Authorization": f"Bearer {token}"}
        statuses = []
        for idx in range(6):
            r = await c.post(
                "/mcp",
                headers=headers,
                json={"jsonrpc": "2.0", "id": idx, "method": "ping"},
            )
            statuses.append(r.status_code)
        assert statuses[:5] == [200, 200, 200, 200, 200]
        assert statuses[5] == 429


async def test_mcp_providers_never_leak_secrets(tmp_path: Path) -> None:
    app = create_app(_mcp_settings(tmp_path))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c:
        secret = "sk-test-super-secret-value-99999"
        token = await _bootstrap_and_create_token(c, ["providers:read", "providers:control"])
        headers = {"Authorization": f"Bearer {token}"}
        created = await c.post(
            "/api/v1/providers",
            headers=headers,
            json={
                "name": "openai-mcp-test",
                "provider_type": "openai",
                "base_url": "https://api.openai.com/v1",
            },
        )
        assert created.status_code == 201
        pid = str(created.json()["id"])
        sec = await c.put(
            f"/api/v1/providers/{pid}/secret",
            headers=headers,
            json={"api_key": secret},
        )
        assert sec.status_code == 200

        res = await c.post(
            "/mcp",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": "p1",
                "method": "tools/call",
                "params": {"name": "providers_list", "arguments": {}},
            },
        )
        assert res.status_code == 200
        body_text = res.text
        assert secret not in body_text
        assert "ciphertext" not in body_text
        assert "nonce" not in body_text

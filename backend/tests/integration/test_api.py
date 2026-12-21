"""API integration tests covering auth, CSRF, vault, CRUD, registry, and system APIs."""

from __future__ import annotations

import json
from pathlib import Path

from httpx import AsyncClient

from app.config import Settings
from tests.conftest import TEST_ADMIN_PASSWORD, TEST_BOOTSTRAP_TOKEN


async def test_auth_bootstrap_lockout_and_csrf(client: AsyncClient) -> None:
    status = await client.get("/api/v1/auth/setup-status")
    assert status.status_code == 200
    assert status.json() == {"needs_setup": True}

    bad_setup = await client.post(
        "/api/v1/auth/setup",
        json={
            "bootstrap_token": "wrong-token-value",
            "username": "admin",
            "password": TEST_ADMIN_PASSWORD,
        },
    )
    assert bad_setup.status_code == 403

    good_setup = await client.post(
        "/api/v1/auth/setup",
        json={
            "bootstrap_token": TEST_BOOTSTRAP_TOKEN,
            "username": "admin",
            "password": TEST_ADMIN_PASSWORD,
        },
    )
    assert good_setup.status_code == 201

    second_setup = await client.post(
        "/api/v1/auth/setup",
        json={
            "bootstrap_token": TEST_BOOTSTRAP_TOKEN,
            "username": "admin2",
            "password": TEST_ADMIN_PASSWORD,
        },
    )
    assert second_setup.status_code == 409

    # Unauthenticated access rejected
    denied = await client.get("/api/v1/agents")
    assert denied.status_code == 401

    # Login sets HttpOnly cookie & returns CSRF token
    login = await client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": TEST_ADMIN_PASSWORD},
    )
    assert login.status_code == 200
    assert "httponly" in login.headers["set-cookie"].lower()
    csrf = str(login.json()["csrf_token"])

    # Mutation without CSRF rejected
    no_csrf = await client.post(
        "/api/v1/providers",
        json={
            "name": "No CSRF",
            "provider_type": "openai",
            "base_url": "https://api.openai.com/v1",
        },
    )
    assert no_csrf.status_code == 403

    # Mutation with valid CSRF succeeds
    with_csrf = await client.post(
        "/api/v1/providers",
        headers={"X-CSRF-Token": csrf},
        json={
            "name": "Primary OpenAI",
            "provider_type": "openai",
            "base_url": "https://api.openai.com/v1",
        },
    )
    assert with_csrf.status_code == 201


async def test_provider_secret_never_exposed(admin_session: tuple[AsyncClient, str]) -> None:
    client, csrf = admin_session
    headers = {"X-CSRF-Token": csrf}

    created = await client.post(
        "/api/v1/providers",
        headers=headers,
        json={
            "name": "OpenAI Prod",
            "provider_type": "openai",
            "base_url": "https://api.openai.com/v1",
            "default_model": "gpt-4o-mini",
        },
    )
    assert created.status_code == 201
    provider_id = str(created.json()["id"])

    plaintext_secret = "sk-super-secret-value-987654321"
    rotated = await client.put(
        f"/api/v1/providers/{provider_id}/secret",
        headers=headers,
        json={"api_key": plaintext_secret},
    )
    assert rotated.status_code == 200
    assert plaintext_secret not in rotated.text
    assert rotated.json()["has_secret"] is True
    assert rotated.json()["masked_hint"] == "••••4321"

    listed = await client.get("/api/v1/providers")
    assert listed.status_code == 200
    assert plaintext_secret not in listed.text

    logs = await client.get("/api/v1/logs")
    assert plaintext_secret not in logs.text

    deleted_secret = await client.delete(f"/api/v1/providers/{provider_id}/secret", headers=headers)
    assert deleted_secret.status_code == 204


async def test_agent_crud_permissions_and_unimplemented_runtime(
    admin_session: tuple[AsyncClient, str],
) -> None:
    client, csrf = admin_session
    headers = {"X-CSRF-Token": csrf}

    prov = await client.post(
        "/api/v1/providers",
        headers=headers,
        json={
            "name": "Gemini",
            "provider_type": "gemini",
            "base_url": "https://generativelanguage.googleapis.com",
            "default_model": "gemini-2.5-flash",
        },
    )
    provider_id = str(prov.json()["id"])

    created = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={
            "slug": "notes-agent",
            "name": "Notes Agent",
            "description": "Reads workspace notes.",
            "provider_id": provider_id,
            "model": "gemini-2.5-flash",
        },
    )
    assert created.status_code == 201
    agent_id = str(created.json()["id"])
    assert created.json()["lifecycle_state"] == "created"

    # Real process start -> running with active PID -> stop cleanly
    start = await client.post(f"/api/v1/agents/{agent_id}/start", headers=headers)
    assert start.status_code == 200
    assert start.json()["lifecycle_state"] == "running"
    assert start.json()["active_process"]["pid"] is not None

    processes = await client.get(f"/api/v1/agents/{agent_id}/processes")
    assert processes.status_code == 200
    assert len(processes.json()) == 1

    stopped = await client.post(f"/api/v1/agents/{agent_id}/stop", headers=headers)
    assert stopped.status_code == 200
    assert stopped.json()["lifecycle_state"] == "stopped"

    # Update permissions
    perms = await client.put(
        f"/api/v1/agents/{agent_id}/permissions",
        headers=headers,
        json=[
            {
                "scope_type": "tool",
                "resource_id": "workspace.read_file",
                "action": "invoke",
                "allowed": True,
            }
        ],
    )
    assert perms.status_code == 200
    assert len(perms.json()) == 1
    assert perms.json()[0]["allowed"] is True

    # Disable / Enable / Delete
    disabled = await client.post(f"/api/v1/agents/{agent_id}/disable", headers=headers)
    assert disabled.status_code == 200
    assert disabled.json()["lifecycle_state"] == "disabled"

    deleted = await client.delete(f"/api/v1/agents/{agent_id}", headers=headers)
    assert deleted.status_code == 204


async def test_plugins_mcp_system_settings_and_backup(
    admin_session: tuple[AsyncClient, str],
    test_settings: Settings,
) -> None:
    client, csrf = admin_session
    headers = {"X-CSRF-Token": csrf}

    # Create sample plugin manifest for discovery
    plugin_dir = test_settings.plugins_dir / "sample_plugin"
    plugin_dir.mkdir(parents=True)
    manifest = {
        "name": "sample-plugin",
        "version": "1.0.0",
        "description": "Test plugin",
        "entrypoint": "plugin.py",
        "permissions": ["pure-compute"],
    }
    (plugin_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (plugin_dir / "plugin.py").write_text("# sample plugin entrypoint\n", encoding="utf-8")

    discovered = await client.post("/api/v1/plugins/discover", headers=headers)
    assert discovered.status_code == 200
    assert len(discovered.json()) == 1
    assert discovered.json()[0]["enabled"] is False
    plugin_id = str(discovered.json()[0]["id"])

    enabled = await client.post(f"/api/v1/plugins/{plugin_id}/enable", headers=headers)
    assert enabled.status_code == 200
    assert enabled.json()["enabled"] is True

    # Reject non-allowlisted stdio executable
    bad_mcp = await client.post(
        "/api/v1/mcp/servers",
        headers=headers,
        json={"name": "Bad MCP", "transport": "stdio", "endpoint": "bash", "args": ["-c", "id"]},
    )
    assert bad_mcp.status_code == 403
    assert bad_mcp.json()["error"]["code"] == "POLICY_DENIED"

    good_mcp = await client.post(
        "/api/v1/mcp/servers",
        headers=headers,
        json={"name": "Notes MCP", "transport": "stdio", "endpoint": "python", "args": ["-m", "m"]},
    )
    assert good_mcp.status_code == 201

    # Readiness, overview, info, metrics, settings, backup
    ready = await client.get("/api/v1/health/ready")
    assert ready.status_code == 200
    assert ready.json()["database_ok"] is True

    overview = await client.get("/api/v1/system/overview")
    assert overview.status_code == 200
    assert overview.json()["plugins_enabled"] == 1
    assert overview.json()["mcp_servers_total"] == 1

    updated_settings = await client.patch(
        "/api/v1/settings",
        headers=headers,
        json={"max_running_agents": 6},
    )
    assert updated_settings.status_code == 200
    assert updated_settings.json()["max_running_agents"] == 6

    backup = await client.post("/api/v1/system/backups", headers=headers)
    assert backup.status_code == 201
    assert backup.json()["integrity_ok"] is True
    assert Path(test_settings.backups_dir / str(backup.json()["filename"])).is_file()

    audit = await client.get("/api/v1/audit")
    assert audit.status_code == 200
    assert len(audit.json()) > 0

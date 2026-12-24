"""Regression tests for every confirmed defect from the independent review."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from tests.conftest import TEST_ADMIN_PASSWORD, TEST_BOOTSTRAP_TOKEN, mark_started


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        env="test",
        data_dir=tmp_path / "data",
        serve_frontend=False,
        bootstrap_token=TEST_BOOTSTRAP_TOKEN,
        master_key="test-master-key-for-regressions",
    )


def _setup_and_login(client: TestClient) -> dict[str, str]:
    setup = client.post(
        "/api/v1/auth/setup",
        json={
            "bootstrap_token": TEST_BOOTSTRAP_TOKEN,
            "username": "admin",
            "password": TEST_ADMIN_PASSWORD,
        },
    )
    assert setup.status_code == 201, setup.text
    login = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": TEST_ADMIN_PASSWORD},
    )
    assert login.status_code == 200, login.text
    return {"X-CSRF-Token": str(login.json()["csrf_token"])}


def test_asgi_entrypoint_and_error_handler_logger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Locks in REG-5 (valid ASGI entrypoint) and REG-4 (logger defined in 500 handler)."""
    settings = _make_settings(tmp_path)
    app = create_app(settings)

    @app.get("/api/v1/_boom")
    async def _boom() -> None:
        raise RuntimeError("boom secret detail")

    with TestClient(app, raise_server_exceptions=False) as client:
        resp = client.get("/api/v1/_boom")
        assert resp.status_code == 500
        body = resp.json()
        assert body["error"]["code"] == "INTERNAL_ERROR"
        assert "boom secret detail" not in resp.text

    # Confirm app.asgi module exposes a FastAPI instance (isolated temp data dir).
    import importlib
    import sys

    from fastapi import FastAPI

    from app.config import get_settings

    monkeypatch.setenv("TERMUX_AI_OS_DATA_DIR", str(tmp_path / "asgi_data"))
    monkeypatch.setenv("TERMUX_AI_OS_ENV", "test")
    get_settings.cache_clear()
    sys.modules.pop("app.asgi", None)
    try:
        asgi_mod = importlib.import_module("app.asgi")
        assert isinstance(asgi_mod.app, FastAPI)
    finally:
        sys.modules.pop("app.asgi", None)
        get_settings.cache_clear()


def test_like_search_escapes_percent_and_underscore(tmp_path: Path) -> None:
    """Locks in REG-2 / REG-3 (binding count + literal ESCAPE '\\' for % and _)."""
    app = create_app(_make_settings(tmp_path))

    with TestClient(app) as client:
        headers = _setup_and_login(client)

        a1 = client.post(
            "/api/v1/agents",
            headers=headers,
            json={"slug": "pct-agent", "name": "Coverage 100% Bot", "model": "gpt-4o-mini"},
        )
        assert a1.status_code == 201
        a2 = client.post(
            "/api/v1/agents",
            headers=headers,
            json={"slug": "plain-agent", "name": "Plain Bot", "model": "gpt-4o-mini"},
        )
        assert a2.status_code == 201

        pct_search = client.get("/api/v1/agents?q=100%25", headers=headers)
        assert pct_search.status_code == 200, pct_search.text
        assert [row["slug"] for row in pct_search.json()] == ["pct-agent"]

        wild_search = client.get("/api/v1/agents?q=%25", headers=headers)
        assert wild_search.status_code == 200
        assert [row["slug"] for row in wild_search.json()] == ["pct-agent"]

        # Log search with literal '%' must match only rows containing '%'
        sys_repo = app.state.system_service._system
        sys_repo.append_log(
            level="info",
            category="system",
            source="test.src",
            message="Disk usage reached 100% full",
        )
        sys_repo.append_log(
            level="info",
            category="system",
            source="test.src",
            message="Normal heartbeat ok",
        )

        log_pct = client.get("/api/v1/logs?q=100%25", headers=headers)
        assert log_pct.status_code == 200, log_pct.text
        assert len(log_pct.json()) == 2
        assert all("100%" in row["message"] for row in log_pct.json())

        log_pct_sys = client.get("/api/v1/logs?category=system&q=100%25", headers=headers)
        assert log_pct_sys.status_code == 200, log_pct_sys.text
        assert len(log_pct_sys.json()) == 1
        assert "100%" in log_pct_sys.json()[0]["message"]

        rpc_logs = client.post(
            "/api/v1/rpc",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "logs.query",
                "params": {"category": "system", "q": "100%"},
            },
        )
        assert rpc_logs.status_code == 200
        assert len(rpc_logs.json()["result"]) == 1


def test_run_failure_branches_do_not_strand_runs_and_capacity_uses_count(tmp_path: Path) -> None:
    """Locks in REG-6 (total_tokens=None on early failure paths) and M-04 (COUNT query)."""
    app = create_app(_make_settings(tmp_path))

    with TestClient(app) as client:
        headers = _setup_and_login(client)
        created = client.post(
            "/api/v1/agents",
            headers=headers,
            json={
                "slug": "run-fail-agent",
                "name": "Run Fail Agent",
                "model": "gpt-4o-mini",
                "max_concurrent_runs": 1,
            },
        )
        assert created.status_code == 201
        agent_id = str(created.json()["id"])
        mark_started(app, agent_id)

        run_service = app.state.run_service
        runs_repo = app.state.db

        # 1. PROVIDER_NOT_ASSIGNED path marks failed cleanly (no TypeError / stranded row)
        r_no_prov = runs_repo.execute(
            "INSERT INTO agent_runs (id, agent_id, status, input_text, cancel_requested, "
            "created_at) VALUES ('run-no-prov', ?, 'queued', 'hi', 0, '2026-01-01T00:00:00.000Z');",
            (agent_id,),
        )
        assert r_no_prov is not None
        asyncio.run(run_service._execute_run("run-no-prov", agent_id, "hi"))
        row1 = run_service._runs.get_run("run-no-prov")
        assert row1 is not None
        assert row1["status"] == "failed"
        assert row1["error_code"] == "PROVIDER_NOT_ASSIGNED"

        # 2. AGENT_NOT_FOUND path marks failed cleanly (no TypeError / stranded row)
        runs_repo.execute(
            "INSERT INTO agent_runs (id, agent_id, status, input_text, cancel_requested, "
            "created_at) VALUES ('run-missing', ?, 'queued', 'hi', 0, '2026-01-01T00:00:01.000Z');",
            (agent_id,),
        )
        asyncio.run(run_service._execute_run("run-missing", "nonexistent-agent-id", "hi"))
        row2 = run_service._runs.get_run("run-missing")
        assert row2 is not None
        assert row2["status"] == "failed"
        assert row2["error_code"] == "AGENT_NOT_FOUND"

        # 3. INVALID_PARAMETERS path marks failed cleanly
        runs_repo.execute(
            "UPDATE agents SET parameters_json = '{bad-json' WHERE id = ?;",
            (agent_id,),
        )
        runs_repo.execute(
            "INSERT INTO agent_runs (id, agent_id, status, input_text, cancel_requested, "
            "created_at) VALUES ('run-bad-params', ?, 'queued', 'hi', 0, "
            "'2026-01-01T00:00:02.000Z');",
            (agent_id,),
        )
        asyncio.run(run_service._execute_run("run-bad-params", agent_id, "hi"))
        row3 = run_service._runs.get_run("run-bad-params")
        assert row3 is not None
        assert row3["status"] == "failed"
        assert row3["error_code"] == "INVALID_PARAMETERS"

        # 4. Capacity check counts active rows even outside the newest 50 runs
        runs_repo.execute(
            "UPDATE agents SET parameters_json = '{}' WHERE id = ?;",
            (agent_id,),
        )
        runs_repo.execute(
            "INSERT INTO agent_runs (id, agent_id, status, input_text, cancel_requested, "
            "created_at) VALUES ('old-running', ?, 'running', 'old', 0, "
            "'2025-01-01T00:00:00.000Z');",
            (agent_id,),
        )
        for i in range(55):
            runs_repo.execute(
                "INSERT INTO agent_runs (id, agent_id, status, input_text, cancel_requested, "
                "created_at) VALUES (?, ?, 'completed', 'ok', 0, ?);",
                (f"done-{i}", agent_id, f"2026-02-01T00:00:{i:02d}.000Z"),
            )

        capped = client.post(
            f"/api/v1/agents/{agent_id}/runs",
            headers=headers,
            json={"input_text": "blocked by old running"},
        )
        assert capped.status_code == 429
        assert capped.json()["error"]["code"] == "CAPACITY_EXCEEDED"


def test_token_scope_enforcement_rest_and_rpc_parity(tmp_path: Path) -> None:
    """Locks in C-07, H-01, H-02, and L-03 (token validation + REST/RPC scope parity)."""
    app = create_app(_make_settings(tmp_path))

    with TestClient(app) as client:
        headers = _setup_and_login(client)

        # Invalid scope rejected at creation
        bad_scope = client.post(
            "/api/v1/auth/tokens",
            headers=headers,
            json={"name": "Bad Scope", "scopes": ["not:a:scope"]},
        )
        assert bad_scope.status_code == 403

        # Malformed expires_at rejected with 422 (L-03)
        bad_expiry = client.post(
            "/api/v1/auth/tokens",
            headers=headers,
            json={"name": "Bad Expiry", "scopes": ["logs:read"], "expires_at": "not-a-date"},
        )
        assert bad_expiry.status_code == 422

        # Session user (scopes=None) keeps full RBAC access
        created = client.post(
            "/api/v1/agents",
            headers=headers,
            json={"slug": "scope-agent", "name": "Scope Agent", "model": "gpt-4o-mini"},
        )
        assert created.status_code == 201
        agent_id = str(created.json()["id"])

        # Mint logs:read-only token
        logs_tok = client.post(
            "/api/v1/auth/tokens",
            headers=headers,
            json={"name": "Logs Only", "scopes": ["logs:read"]},
        )
        assert logs_tok.status_code == 201
        logs_bearer = {"Authorization": f"Bearer {logs_tok.json()['secret_once']}"}

        assert client.get("/api/v1/logs", headers=logs_bearer).status_code == 200
        assert client.get("/api/v1/agents", headers=logs_bearer).status_code == 403
        assert (
            client.post(
                "/api/v1/agents",
                headers=logs_bearer,
                json={"slug": "x-a", "name": "XA", "model": "m"},
            ).status_code
            == 403
        )
        assert client.delete(f"/api/v1/agents/{agent_id}", headers=logs_bearer).status_code == 403
        assert (
            client.patch(
                "/api/v1/settings",
                headers=logs_bearer,
                json={"max_running_agents": 2},
            ).status_code
            == 403
        )

        # JSON-RPC 2.0 must enforce the exact same scopes (no bypass!)
        rpc_logs_ok = client.post(
            "/api/v1/rpc",
            headers=logs_bearer,
            json={"jsonrpc": "2.0", "id": 1, "method": "logs.query", "params": {}},
        )
        assert rpc_logs_ok.status_code == 200
        assert "result" in rpc_logs_ok.json()

        for method, params in [
            ("agent.delete", {"agent_id": agent_id}),
            ("agent.run.create", {"agent_id": agent_id, "input_text": "hi"}),
            ("tool.invoke", {"agent_id": agent_id, "tool_name": "time.now", "arguments": {}}),
            ("settings.update", {"max_running_agents": 2}),
            ("agent.list", {}),
        ]:
            rpc_denied = client.post(
                "/api/v1/rpc",
                headers=logs_bearer,
                json={"jsonrpc": "2.0", "id": 2, "method": method, "params": params},
            )
            assert rpc_denied.status_code == 200
            err = rpc_denied.json()["error"]
            assert err["code"] == -32002, f"{method} should be forbidden, got {err}"
            assert err["data"]["domain_code"] == "FORBIDDEN"

        # Mint agents:read-only token — allowed to read agents, forbidden to mutate
        ar_tok = client.post(
            "/api/v1/auth/tokens",
            headers=headers,
            json={"name": "Agents Read", "scopes": ["agents:read"]},
        )
        assert ar_tok.status_code == 201
        ar_bearer = {"Authorization": f"Bearer {ar_tok.json()['secret_once']}"}
        assert client.get("/api/v1/agents", headers=ar_bearer).status_code == 200
        assert (
            client.post(
                "/api/v1/agents",
                headers=ar_bearer,
                json={"slug": "nope-a", "name": "Nope", "model": "m"},
            ).status_code
            == 403
        )
        assert client.delete(f"/api/v1/agents/{agent_id}", headers=ar_bearer).status_code == 403


def test_rpc_error_code_map_includes_tool_step_limit_and_memory_empty(tmp_path: Path) -> None:
    """Locks in H-03: TOOL_STEP_LIMIT and MEMORY_EMPTY must map to specific RPC codes,
    not fall through to INTERNAL_ERROR (-32603)."""
    from app.api.rpc.dispatcher import _ERROR_CODE_MAP

    assert _ERROR_CODE_MAP["TOOL_STEP_LIMIT"] == -32019
    assert _ERROR_CODE_MAP["MEMORY_EMPTY"] == -32020

"""Integration tests for Tier 2 Developer Mode MCP tools, OAuth 2.1, guards, and rollback."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import subprocess
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
import pytest

from app.api.mcp import dev_tools
from app.api.mcp.dev_guard import DevModeState, assert_writable_path, resolve_project_path
from app.config import Settings
from app.domain.errors import AppError
from app.main import create_app


def _make_git_repo(root: Path) -> str:
    subprocess.run(["git", "init"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=root, check=True)
    (root / "hello.txt").write_text("v1\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=root, check=True, capture_output=True)
    sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True
    )
    return sha.stdout.strip()


def _mcp_rpc(method: str, params: dict[str, Any] | None = None, req_id: int = 1) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}


def test_path_escapes_blocked_files_and_protected_paths(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("nope", encoding="utf-8")
    link = root / "escape.txt"
    link.symlink_to(outside)

    for bad in ("../secret.txt", "/etc/passwd", "escape.txt", ".env", ".env.local",
                "keys/server.key", "secrets/master.key", "db/termux_ai_os.db", ".ssh/id_rsa"):
        with pytest.raises(AppError):
            resolve_project_path(root, bad)

    for protected in (
        "backend/app/security/rbac.py",
        "backend/app/api/dependencies.py",
        "backend/app/api/mcp/dev_guard.py",
        "backend/app/api/mcp/dev_tools.py",
        "backend/app/api/mcp/oauth.py",
        "backend/app/db/repositories/system.py",
    ):
        with pytest.raises(AppError, match="protected"):
            assert_writable_path(root, protected)


def test_dev_mode_auto_expires() -> None:
    state = DevModeState(enabled=True, ttl_seconds=60.0, started_at=time.monotonic() - 120.0)
    assert not state.is_active()
    assert state.remaining_seconds() == 0.0


async def _setup_admin(
    tmp_path: Path, *, dev_mode: bool, repo: Path
) -> tuple[Any, httpx.AsyncClient, str]:
    settings = Settings(
        env="test",
        data_dir=tmp_path / "data",
        bootstrap_token="boot-dev-test-123456",
        mcp_server_enabled=True,
        dev_mode=dev_mode,
        dev_project_root=repo,
        serve_frontend=False,
    )
    app = create_app(settings)
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8000"
    )
    r = await client.post(
        "/api/v1/auth/setup",
        json={"bootstrap_token": "boot-dev-test-123456", "username": "admin",
              "password": "AdminPassword123!"},
    )
    assert r.status_code == 201
    login = await client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": "AdminPassword123!"}
    )
    assert login.status_code == 200
    csrf = str(login.json()["csrf_token"])
    client.headers["X-CSRF-Token"] = csrf
    return app, client, csrf


async def test_missing_auth_returns_401_with_oauth_metadata(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _make_git_repo(repo)
    app = create_app(
        Settings(
            env="test",
            data_dir=tmp_path / "data",
            bootstrap_token="boot-1234567890",
            mcp_server_enabled=True,
            dev_mode=True,
            dev_project_root=repo,
            serve_frontend=False,
        )
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8000"
    ) as c:
        res = await c.post("/mcp", json=_mcp_rpc("tools/list"))
        assert res.status_code == 401
        assert "oauth-protected-resource" in res.headers.get("WWW-Authenticate", "")


async def test_expired_dev_mode_hides_and_denies_tier2_but_keeps_tier1(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _make_git_repo(repo)
    app, c, _csrf = await _setup_admin(tmp_path, dev_mode=True, repo=repo)
    try:
        # Active: Tier 2 visible with destructiveHint annotation.
        lst = (await c.post("/mcp", json=_mcp_rpc("tools/list"))).json()["result"]["tools"]
        names = {t["name"] for t in lst}
        assert "system_overview" in names
        assert "file_write" in names
        file_write_meta = next(t for t in lst if t["name"] == "file_write")
        assert file_write_meta["annotations"]["readOnlyHint"] is False
        assert file_write_meta["annotations"]["destructiveHint"] is True

        # Expired: Tier 2 hidden and denied, Tier 1 still works.
        app.state.dev_mode_state.started_at -= 4000.0
        lst2 = (await c.post("/mcp", json=_mcp_rpc("tools/list"))).json()["result"]["tools"]
        names2 = {t["name"] for t in lst2}
        assert "system_overview" in names2
        assert "file_write" not in names2

        denied = (await c.post(
            "/mcp",
            json=_mcp_rpc("tools/call", {"name": "file_read", "arguments": {"path": "hello.txt"}}),
        )).json()
        assert "error" in denied
    finally:
        await c.aclose()


async def test_oauth_pkce_flow_and_scope_separation(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _make_git_repo(repo)
    _app, c, _csrf = await _setup_admin(tmp_path, dev_mode=True, repo=repo)
    try:
        meta = (await c.get("/.well-known/oauth-authorization-server")).json()
        assert meta["code_challenge_methods_supported"] == ["S256"]

        reg = (await c.post(
            "/oauth/register",
            json={"client_name": "Claude", "redirect_uris": ["http://localhost/cb"]},
        )).json()
        cid = reg["client_id"]
        verifier = "v" * 48
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode("ascii")).digest()
        ).rstrip(b"=").decode("ascii")

        auth_res = await c.post(
            "/oauth/authorize",
            data={
                "client_id": cid,
                "redirect_uri": "http://localhost/cb",
                "code_challenge": challenge,
                "scope": "dev:read",
                "decision": "approve",
            },
            follow_redirects=False,
        )
        assert auth_res.status_code == 302
        code = auth_res.headers["location"].split("code=")[1]

        bad = await c.post(
            "/oauth/token",
            data={
                "grant_type": "authorization_code",
                "code": code,
                "client_id": cid,
                "redirect_uri": "http://localhost/cb",
                "code_verifier": "wrong",
            },
        )
        assert bad.status_code == 400

        # Code is single-use; re-approve for valid exchange.
        auth_res2 = await c.post(
            "/oauth/authorize",
            data={
                "client_id": cid,
                "redirect_uri": "http://localhost/cb",
                "code_challenge": challenge,
                "scope": "dev:read",
                "decision": "approve",
            },
            follow_redirects=False,
        )
        code2 = auth_res2.headers["location"].split("code=")[1]
        tok = (await c.post(
            "/oauth/token",
            data={
                "grant_type": "authorization_code",
                "code": code2,
                "client_id": cid,
                "redirect_uri": "http://localhost/cb",
                "code_verifier": verifier,
            },
        )).json()
        bearer = tok["access_token"]

        c.cookies.clear()
        c.headers["Authorization"] = f"Bearer {bearer}"
        denied = (await c.post(
            "/mcp",
            json=_mcp_rpc(
                "tools/call",
                {"name": "file_write", "arguments": {"path": "x.txt", "content": "1"}},
            ),
        )).json()
        assert "error" in denied
        ok = (await c.post(
            "/mcp",
            json=_mcp_rpc("tools/call", {"name": "file_read", "arguments": {"path": "hello.txt"}}),
        )).json()
        assert "result" in ok
    finally:
        await c.aclose()


async def test_service_restart_rolls_back_on_failed_health(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    checkpoint = _make_git_repo(repo)
    app, c, _csrf = await _setup_admin(tmp_path, dev_mode=True, repo=repo)
    app.state.dev_mode_state.last_checkpoint = checkpoint
    (repo / "hello.txt").write_text("broken\n", encoding="utf-8")

    calls: list[list[str]] = []

    async def fake_exec(
        argv: list[str], *, cwd: Path, timeout: float = 30.0
    ) -> tuple[int, str, bool]:
        calls.append(argv)
        if argv[:2] == ["git", "reset"]:
            (repo / "hello.txt").write_text("v1\n", encoding="utf-8")
        return (0, "ok", False)

    monkeypatch.setattr(dev_tools, "_exec", fake_exec)
    monkeypatch.setattr(dev_tools, "_health_ok", lambda _url: False)
    monkeypatch.setattr(asyncio, "sleep", lambda _s: _noop())

    async def _noop() -> None:
        return None

    try:
        res = (await c.post(
            "/mcp", json=_mcp_rpc("tools/call", {"name": "service_restart", "arguments": {}})
        )).json()
        assert "result" in res
        assert any(cmd[:3] == ["git", "reset", "--hard"] for cmd in calls)
        assert (repo / "hello.txt").read_text(encoding="utf-8") == "v1\n"
    finally:
        await c.aclose()


async def test_static_env_token_survives_restart_and_dev_status_lists_tools(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _make_git_repo(repo)
    app = create_app(
        Settings(
            env="test",
            data_dir=tmp_path / "data",
            bootstrap_token="boot-static-123456",
            mcp_server_enabled=True,
            dev_mode=True,
            dev_project_root=repo,
            mcp_static_token="env-secret-token-for-test",
            serve_frontend=False,
        )
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8000"
    ) as c:
        reg = await c.post(
            "/oauth/register",
            json={"client_name": "Claude", "redirect_uris": ["http://localhost/cb"]},
        )
        assert reg.status_code == 201
        cid = reg.json()["client_id"]
        # Persisted on disk so restarts keep registered clients.
        clients_file = tmp_path / "data" / "secrets" / "oauth_clients.json"
        assert clients_file.is_file()
        assert cid in clients_file.read_text(encoding="utf-8")

        c.headers["Authorization"] = "Bearer env-secret-token-for-test"
        res = await c.post("/mcp", json=_mcp_rpc("tools/list"))
        assert res.status_code == 200
        names = {t["name"] for t in res.json()["result"]["tools"]}
        assert "system_overview" in names
        assert "file_write" in names
        assert "command_run" in names

        c.headers["Authorization"] = "Bearer wrong-token"
        bad = await c.post("/mcp", json=_mcp_rpc("tools/list"))
        assert bad.status_code == 401


async def test_oauth_scopes_consent_and_tool_annotations(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _make_git_repo(repo)
    app, c, _csrf = await _setup_admin(tmp_path, dev_mode=True, repo=repo)
    try:
        # 1. Metadata & 401 WWW-Authenticate advertise real scopes including dev:write.
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8000"
        ) as anon_c:
            unauth = await anon_c.post("/mcp", json=_mcp_rpc("tools/list"))
            assert unauth.status_code == 401
            wa = unauth.headers.get("www-authenticate", "")
            assert "dev:write" in wa
            assert "resource_metadata=" in wa

        prm = (await c.get("/.well-known/oauth-protected-resource")).json()
        asm = (await c.get("/.well-known/oauth-authorization-server")).json()
        for meta in (prm, asm):
            scopes_sup = set(meta["scopes_supported"])
            assert {"settings:read", "providers:read", "logs:read", "dev:read", "dev:write"} <= (
                scopes_sup
            )
            assert "system:read" not in scopes_sup

        # 2. Register OAuth client (admin session is already authenticated via _setup_admin).
        reg = await c.post(
            "/oauth/register",
            json={"client_name": "Claude", "redirect_uris": ["http://localhost/cb"]},
        )
        assert reg.status_code == 201
        cid = reg.json()["client_id"]

        async def _exchange_oauth_token(requested: str, approved: list[str] | None) -> str:
            verifier = "v" * 48
            challenge = (
                base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
                .rstrip(b"=")
                .decode("ascii")
            )
            prompt = await c.get(
                "/oauth/authorize",
                params={
                    "response_type": "code",
                    "client_id": cid,
                    "redirect_uri": "http://localhost/cb",
                    "code_challenge": challenge,
                    "code_challenge_method": "S256",
                    "scope": requested,
                    "state": "st1",
                },
                follow_redirects=False,
            )
            assert prompt.status_code == 302
            assert "/oauth/consent?req=" in prompt.headers["location"]
            consent = await c.get(prompt.headers["location"])
            assert consent.status_code == 200
            assert 'name="access_mode"' in consent.text
            form: list[tuple[str, str]] = [
                ("client_id", cid),
                ("redirect_uri", "http://localhost/cb"),
                ("code_challenge", challenge),
                ("requested_scope", requested),
                ("state", "st1"),
                ("decision", "approve"),
            ]
            if approved is not None:
                form.extend(("approved_scopes", s) for s in approved)
            dec = await c.post(
                "/oauth/authorize",
                content=urlencode(form),
                headers={"content-type": "application/x-www-form-urlencoded"},
                follow_redirects=False,
            )
            assert dec.status_code == 302
            code = parse_qs(urlparse(dec.headers["location"]).query)["code"][0]
            tok = await c.post(
                "/oauth/token",
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "client_id": cid,
                    "redirect_uri": "http://localhost/cb",
                    "code_verifier": verifier,
                },
            )
            assert tok.status_code == 200
            return str(tok.json()["access_token"])

        # 3. Read-only OAuth token (no dev scopes approved) sees exactly 17 tools.
        ro_token = await _exchange_oauth_token("", None)
        # Send no scope -> default read-only scopes (5 read scopes) via legacy form POST.
        verifier_ro = "r" * 48
        challenge_ro = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier_ro.encode("ascii")).digest())
            .rstrip(b"=")
            .decode("ascii")
        )
        dec_ro = await c.post(
            "/oauth/authorize",
            data={
                "client_id": cid,
                "redirect_uri": "http://localhost/cb",
                "code_challenge": challenge_ro,
                "scope": "",
                "decision": "approve",
            },
            follow_redirects=False,
        )
        code_ro = parse_qs(urlparse(dec_ro.headers["location"]).query)["code"][0]
        tok_ro = await c.post(
            "/oauth/token",
            data={
                "grant_type": "authorization_code",
                "code": code_ro,
                "client_id": cid,
                "redirect_uri": "http://localhost/cb",
                "code_verifier": verifier_ro,
            },
        )
        ro_access = str(tok_ro.json()["access_token"])
        assert ro_token != ro_access

        # Use a cookie-less client so auth comes strictly from the OAuth Bearer token.
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8000"
        ) as bearer_c:
            ro_res = await bearer_c.post(
                "/mcp",
                json=_mcp_rpc("tools/list"),
                headers={"Authorization": f"Bearer {ro_access}"},
            )
            assert ro_res.status_code == 200
            ro_tools = ro_res.json()["result"]["tools"]
            assert len(ro_tools) == 17

            # 4. Full OAuth token with write scopes approved on consent sees all 36 tools.
            full_scopes = [
                "settings:read",
                "agents:read",
                "providers:read",
                "tools:read",
                "logs:read",
                "agents:control",
                "runs:execute",
                "dev:read",
                "dev:write",
            ]
            rw_access = await _exchange_oauth_token(" ".join(full_scopes), full_scopes)
            rw_res = await bearer_c.post(
                "/mcp",
                json=_mcp_rpc("tools/list"),
                headers={"Authorization": f"Bearer {rw_access}"},
            )
            assert rw_res.status_code == 200
            rw_tools = {t["name"]: t["annotations"] for t in rw_res.json()["result"]["tools"]}
            assert len(rw_tools) == 36

            # 5. Verify updated annotations.
            assert rw_tools["file_write"]["destructiveHint"] is True
            assert rw_tools["file_patch"]["destructiveHint"] is True
            assert rw_tools["agent_update"]["destructiveHint"] is True
            assert rw_tools["run_tests"]["readOnlyHint"] is False
            assert rw_tools["run_lint"]["readOnlyHint"] is False
    finally:
        await c.aclose()


async def test_mcp_discover_and_initialize_instructions_with_dev_mode(tmp_path: Path) -> None:
    """Regression: _server_instructions must pass Principal to has_scope."""
    from types import SimpleNamespace

    from app.api.mcp.server import _READ_ONLY_INSTRUCTIONS, _server_instructions
    from app.domain.enums import UserRole
    from app.services.principal import Principal

    repo = tmp_path / "repo"
    repo.mkdir()
    _make_git_repo(repo)
    app, c, _csrf = await _setup_admin(tmp_path, dev_mode=True, repo=repo)
    try:
        for method in ("server/discover", "initialize"):
            res = await c.post("/mcp", json=_mcp_rpc(method))
            assert res.status_code == 200
            instructions = res.json()["result"]["instructions"]
            assert "Tier 2 Developer Mode" in instructions

        # API token without dev:write receives read-only instructions.
        fake_req = SimpleNamespace(app=app)
        ro_principal = Principal(
            user_id="tok-user",
            username="ro-mcp",
            role=UserRole.ADMIN,
            auth_type="api_token",
            token_id="tok-1",
            scopes=["dev:read", "agents:read"],
        )
        assert _server_instructions(ro_principal, request=fake_req) == _READ_ONLY_INSTRUCTIONS  # type: ignore[arg-type]

        # When dev mode expires, session admin also gets read-only instructions.
        app.state.dev_mode_state.started_at -= 4000.0
        res = await c.post("/mcp", json=_mcp_rpc("initialize"))
        assert res.status_code == 200
        assert "Read-only Termux AI OS MCP server" in res.json()["result"]["instructions"]
    finally:
        await c.aclose()

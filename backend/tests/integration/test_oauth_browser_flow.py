"""Integration tests for the mobile-first OAuth 2.1 browser flow."""

from __future__ import annotations

import base64
import hashlib
import re
import subprocess
import time
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from app.config import Settings
from app.main import create_app


def _make_git_repo(root: Path) -> None:
    subprocess.run(["git", "init"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=root, check=True)
    (root / "hello.txt").write_text("v1\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=root, check=True, capture_output=True)


def _pkce_pair(seed: str = "x") -> tuple[str, str]:
    verifier = seed * 48
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    return verifier, challenge


def _extract_hidden(html_text: str, name: str) -> str:
    m = re.search(rf'name="{re.escape(name)}"\s+value="([^"]*)"', html_text)
    assert m is not None, f"Missing hidden field {name}"
    return m.group(1)


def _extract_continue_url(html_text: str) -> str:
    m = re.search(r'<a class="btn btn-primary btn-full" href="([^"]+)">Continue</a>', html_text)
    assert m is not None, "Missing Continue button URL"
    return m.group(1).replace("&amp;", "&")


async def _make_app_and_client(tmp_path: Path) -> tuple[object, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _make_git_repo(repo)
    app = create_app(
        Settings(
            env="test",
            data_dir=tmp_path / "data",
            bootstrap_token="boot-oauth-123456",
            mcp_server_enabled=True,
            dev_mode=True,
            dev_project_root=repo,
            serve_frontend=False,
        )
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8000"
    ) as setup_c:
        reg_setup = await setup_c.post(
            "/api/v1/auth/setup",
            json={
                "bootstrap_token": "boot-oauth-123456",
                "username": "admin",
                "password": "StrongPassword!123",
            },
        )
        assert reg_setup.status_code == 201
        reg = await setup_c.post(
            "/oauth/register",
            json={
                "client_name": "Claude Phone",
                "redirect_uris": ["https://claude.ai/api/mcp/auth_callback"],
            },
        )
        assert reg.status_code == 201
        return app, str(reg.json()["client_id"])


async def test_full_browser_oauth_flow(tmp_path: Path) -> None:
    app, cid = await _make_app_and_client(tmp_path)
    ngrok_headers = {
        "X-Forwarded-Proto": "https",
        "X-Forwarded-Host": "demo.ngrok.app",
        "Accept": "text/html",
    }
    redir = "https://claude.ai/api/mcp/auth_callback"

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),  # type: ignore[arg-type]
        base_url="https://demo.ngrok.app",
    ) as c:
        # Metadata uses public HTTPS ngrok URL, not 127.0.0.1.
        prm = (await c.get("/.well-known/oauth-protected-resource", headers=ngrok_headers)).json()
        assert prm["resource"] == "https://demo.ngrok.app/mcp"
        assert prm["authorization_servers"] == ["https://demo.ngrok.app"]

        # Invalid client returns HTML for browsers, JSON for API callers.
        bad_html = await c.get(
            "/oauth/authorize",
            params={
                "response_type": "code",
                "client_id": "unknown",
                "redirect_uri": redir,
                "code_challenge": "abc",
                "code_challenge_method": "S256",
            },
            headers=ngrok_headers,
        )
        assert bad_html.status_code == 400
        assert "text/html" in bad_html.headers["content-type"]
        assert bad_html.headers["x-frame-options"] == "DENY"

        bad_json = await c.get(
            "/oauth/authorize",
            params={
                "response_type": "code",
                "client_id": cid,
                "redirect_uri": "https://evil.example/cb",
                "code_challenge": "abc",
                "code_challenge_method": "S256",
            },
            headers={"Accept": "application/json"},
        )
        assert bad_json.status_code == 400
        assert bad_json.json()["error"] == "invalid_client"

        # 1. Signed out -> 302 to HTTPS ngrok login page with only req ID.
        v_ro, ch_ro = _pkce_pair("a")
        auth_res = await c.get(
            "/oauth/authorize",
            params={
                "response_type": "code",
                "client_id": cid,
                "redirect_uri": redir,
                "code_challenge": ch_ro,
                "code_challenge_method": "S256",
                "scope": "dev:read dev:write",
                "state": "st-ro",
            },
            headers=ngrok_headers,
            follow_redirects=False,
        )
        assert auth_res.status_code == 302
        login_url = auth_res.headers["location"]
        assert login_url.startswith("https://demo.ngrok.app/oauth/login?req=")
        req_id = parse_qs(urlparse(login_url).query)["req"][0]

        login_page = await c.get(f"/oauth/login?req={req_id}", headers=ngrok_headers)
        assert login_page.status_code == 200
        assert login_page.headers["x-frame-options"] == "DENY"
        assert "frame-ancestors 'none'" in login_page.headers["content-security-policy"]
        assert "Claude Phone" in login_page.text
        assert "claude.ai" in login_page.text
        csrf = _extract_hidden(login_page.text, "csrf_token")

        # Bad CSRF rejected with 403.
        bad_csrf = await c.post(
            "/oauth/login",
            content=urlencode(
                {"req": req_id, "csrf_token": "wrong", "username": "admin", "password": "x"}
            ),
            headers={**ngrok_headers, "content-type": "application/x-www-form-urlencoded"},
        )
        assert bad_csrf.status_code == 403

        # Wrong password -> friendly HTML 401 banner.
        wrong_pw = await c.post(
            "/oauth/login",
            content=urlencode(
                {"req": req_id, "csrf_token": csrf, "username": "admin", "password": "Wrong!"}
            ),
            headers={**ngrok_headers, "content-type": "application/x-www-form-urlencoded"},
        )
        assert wrong_pw.status_code == 401
        assert "Invalid username or password." in wrong_pw.text

        # Correct password -> Secure, HttpOnly, SameSite=Lax cookie + redirect to consent.
        ok_login = await c.post(
            "/oauth/login",
            content=urlencode(
                {
                    "req": req_id,
                    "csrf_token": csrf,
                    "username": "admin",
                    "password": "StrongPassword!123",
                }
            ),
            headers={**ngrok_headers, "content-type": "application/x-www-form-urlencoded"},
            follow_redirects=False,
        )
        assert ok_login.status_code == 303
        assert ok_login.headers["location"] == f"https://demo.ngrok.app/oauth/consent?req={req_id}"
        set_cookies = [v.lower() for v in ok_login.headers.get_list("set-cookie")]
        sess_cookie = next(sc for sc in set_cookies if sc.startswith("tao_session="))
        assert "httponly" in sess_cookie
        assert "samesite=lax" in sess_cookie
        assert "secure" in sess_cookie

        # 2. Consent defaults to read only -> approve -> Connected page -> 17 tools.
        consent_html = await c.get(f"/oauth/consent?req={req_id}", headers=ngrok_headers)
        assert consent_html.status_code == 200
        assert 'value="read_only" checked' in consent_html.text
        assert "Read + Developer (write)" in consent_html.text
        consent_csrf = _extract_hidden(consent_html.text, "csrf_token")

        approved_ro = await c.post(
            "/oauth/consent",
            content=urlencode(
                {
                    "req": req_id,
                    "csrf_token": consent_csrf,
                    "access_mode": "read_only",
                    "decision": "approve",
                }
            ),
            headers={**ngrok_headers, "content-type": "application/x-www-form-urlencoded"},
        )
        assert approved_ro.status_code == 200
        assert "Connected, returning to Claude" in approved_ro.text
        cont_url = _extract_continue_url(approved_ro.text)
        assert cont_url.startswith(redir)
        qs_ro = parse_qs(urlparse(cont_url).query)
        assert qs_ro["state"] == ["st-ro"]
        code_ro = qs_ro["code"][0]

        tok_ro = await c.post(
            "/oauth/token",
            data={
                "grant_type": "authorization_code",
                "code": code_ro,
                "client_id": cid,
                "redirect_uri": redir,
                "code_verifier": v_ro,
            },
        )
        assert tok_ro.status_code == 200
        ro_access = tok_ro.json()["access_token"]

        # Reusing consumed req_id returns friendly expired page.
        reused = await c.get(f"/oauth/consent?req={req_id}", headers=ngrok_headers)
        assert reused.status_code == 400
        assert "Request expired" in reused.text

        # 3. Already signed in -> skips login -> approve write -> 36 tools.
        v_rw, ch_rw = _pkce_pair("b")
        auth_rw = await c.get(
            "/oauth/authorize",
            params={
                "response_type": "code",
                "client_id": cid,
                "redirect_uri": redir,
                "code_challenge": ch_rw,
                "code_challenge_method": "S256",
                "scope": "dev:read dev:write",
                "state": "st-rw",
            },
            headers=ngrok_headers,
            follow_redirects=False,
        )
        assert auth_rw.status_code == 302
        assert auth_rw.headers["location"].startswith("https://demo.ngrok.app/oauth/consent?req=")
        req_rw = parse_qs(urlparse(auth_rw.headers["location"]).query)["req"][0]
        consent_rw = await c.get(f"/oauth/consent?req={req_rw}", headers=ngrok_headers)
        csrf_rw = _extract_hidden(consent_rw.text, "csrf_token")
        approved_rw = await c.post(
            "/oauth/consent",
            content=urlencode(
                {
                    "req": req_rw,
                    "csrf_token": csrf_rw,
                    "access_mode": "write",
                    "decision": "approve",
                }
            ),
            headers={**ngrok_headers, "content-type": "application/x-www-form-urlencoded"},
        )
        code_rw = parse_qs(urlparse(_extract_continue_url(approved_rw.text)).query)["code"][0]
        tok_rw = await c.post(
            "/oauth/token",
            data={
                "grant_type": "authorization_code",
                "code": code_rw,
                "client_id": cid,
                "redirect_uri": redir,
                "code_verifier": v_rw,
            },
        )
        rw_access = tok_rw.json()["access_token"]

        # Check tools/list counts, initialize instructions, and logs_query events.
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),  # type: ignore[arg-type]
            base_url="http://127.0.0.1:8000",
        ) as bearer_c:
            init_rpc = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
            ro_init = await bearer_c.post(
                "/mcp", json=init_rpc, headers={"Authorization": f"Bearer {ro_access}"}
            )
            assert "Read-only" in ro_init.json()["result"]["instructions"]
            rw_init = await bearer_c.post(
                "/mcp", json=init_rpc, headers={"Authorization": f"Bearer {rw_access}"}
            )
            assert "Developer Mode" in rw_init.json()["result"]["instructions"]

            assert "dev:write" not in tok_ro.json()["scope"].split()
            assert "dev:write" in tok_rw.json()["scope"].split()

            rpc = {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
            r_ro = await bearer_c.post(
                "/mcp", json=rpc, headers={"Authorization": f"Bearer {ro_access}"}
            )
            assert len(r_ro.json()["result"]["tools"]) == 17
            r_rw = await bearer_c.post(
                "/mcp", json=rpc, headers={"Authorization": f"Bearer {rw_access}"}
            )
            assert len(r_rw.json()["result"]["tools"]) == 36

            logs_rpc = {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "logs_query", "arguments": {"category": "mcp", "limit": 20}},
            }
            logs_res = await bearer_c.post(
                "/mcp", json=logs_rpc, headers={"Authorization": f"Bearer {rw_access}"}
            )
            assert logs_res.status_code == 200
            raw_logs = logs_res.json()["result"]["content"][0]["text"]
            assert "mcp.oauth_consent" in raw_logs
            assert "mcp.tools_list" in raw_logs
            assert ro_access not in raw_logs
            assert rw_access not in raw_logs
            assert '"tool_count": 36' in raw_logs or '"tool_count":36' in raw_logs
            assert '"tool_count": 17' in raw_logs or '"tool_count":17' in raw_logs

        # 4. Deny redirects with error=access_denied and state.
        _v_d, ch_d = _pkce_pair("d")
        auth_d = await c.get(
            "/oauth/authorize",
            params={
                "response_type": "code",
                "client_id": cid,
                "redirect_uri": redir,
                "code_challenge": ch_d,
                "code_challenge_method": "S256",
                "state": "st-deny",
            },
            headers=ngrok_headers,
            follow_redirects=False,
        )
        req_d = parse_qs(urlparse(auth_d.headers["location"]).query)["req"][0]
        consent_d = await c.get(f"/oauth/consent?req={req_d}", headers=ngrok_headers)
        csrf_d = _extract_hidden(consent_d.text, "csrf_token")
        denied = await c.post(
            "/oauth/consent",
            content=urlencode({"req": req_d, "csrf_token": csrf_d, "decision": "deny"}),
            headers={**ngrok_headers, "content-type": "application/x-www-form-urlencoded"},
            follow_redirects=False,
        )
        assert denied.status_code == 302
        qs_d = parse_qs(urlparse(denied.headers["location"]).query)
        assert denied.headers["location"].startswith(redir)
        assert qs_d["error"] == ["access_denied"]
        assert qs_d["state"] == ["st-deny"]

        # 5. Expired request returns friendly HTML 400.
        _v_e, ch_e = _pkce_pair("e")
        auth_e = await c.get(
            "/oauth/authorize",
            params={
                "response_type": "code",
                "client_id": cid,
                "redirect_uri": redir,
                "code_challenge": ch_e,
                "code_challenge_method": "S256",
            },
            headers=ngrok_headers,
            follow_redirects=False,
        )
        req_e = parse_qs(urlparse(auth_e.headers["location"]).query)["req"][0]
        app.state.oauth_pending[req_e].expires_at = time.monotonic() - 1  # type: ignore[attr-defined]
        exp_res = await c.get(f"/oauth/consent?req={req_e}", headers=ngrok_headers)
        assert exp_res.status_code == 400
        assert "Request expired" in exp_res.text

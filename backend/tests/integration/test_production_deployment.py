"""Integration tests for Phase 8: production static serving, metrics, and backup/restore."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.runtime.resources import parse_proc_meminfo
from tests.conftest import TEST_ADMIN_PASSWORD, TEST_BOOTSTRAP_TOKEN


def _prod_settings(tmp_path: Path, dist_dir: Path) -> Settings:
    return Settings(
        _env_file=None,
        env="production",
        data_dir=tmp_path / "data",
        serve_frontend=True,
        frontend_dist_dir=dist_dir,
        bootstrap_token=TEST_BOOTSTRAP_TOKEN,
        master_key="test-master-key-for-production-tests",
    )


def _setup_admin(client: TestClient) -> dict[str, str]:
    assert (
        client.post(
            "/api/v1/auth/setup",
            json={
                "bootstrap_token": TEST_BOOTSTRAP_TOKEN,
                "username": "admin",
                "password": TEST_ADMIN_PASSWORD,
            },
        ).status_code
        == 201
    )
    login = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": TEST_ADMIN_PASSWORD},
    )
    assert login.status_code == 200
    return {"X-CSRF-Token": str(login.json()["csrf_token"])}


def test_parse_proc_meminfo_linux_sample() -> None:
    sample = (
        "MemTotal:        4000000 kB\nMemFree:          500000 kB\nMemAvailable:    1500000 kB\n"
    )
    total, used = parse_proc_meminfo(sample)
    assert total == 4000000 * 1024
    assert used == 2500000 * 1024
    assert parse_proc_meminfo("invalid") == (None, None)


def test_production_spa_serving_fallback_and_docs_disabled(tmp_path: Path) -> None:
    dist_dir = tmp_path / "dist"
    assets_dir = dist_dir / "assets"
    assets_dir.mkdir(parents=True)
    (dist_dir / "index.html").write_text("<html><body>Termux AI OS SPA</body></html>", "utf-8")
    (assets_dir / "app.js").write_text("console.log('ok');", "utf-8")

    app = create_app(_prod_settings(tmp_path, dist_dir))
    with TestClient(app) as client:
        root = client.get("/")
        assert root.status_code == 200
        assert "Termux AI OS SPA" in root.text
        assert "default-src 'self'" in root.headers.get("Content-Security-Policy", "")

        asset = client.get("/assets/app.js")
        assert asset.status_code == 200
        assert "console.log" in asset.text

        # SPA route fallback serves index.html without Vite
        spa_route = client.get("/agents/some-id/edit")
        assert spa_route.status_code == 200
        assert "Termux AI OS SPA" in spa_route.text

        # Unknown /api/* returns structured JSON 404 (never index.html)
        missing_api = client.get("/api/v1/does-not-exist")
        assert missing_api.status_code == 404
        assert missing_api.json()["error"]["code"] == "NOT_FOUND"

        # Swagger / OpenAPI disabled in production mode
        assert client.get("/api/docs").status_code == 404
        assert client.get("/api/openapi.json").status_code == 404


def test_backup_list_restore_safety_backup_and_metrics(tmp_path: Path) -> None:
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    (dist_dir / "index.html").write_text("<html>ok</html>", "utf-8")

    app = create_app(_prod_settings(tmp_path, dist_dir))
    with TestClient(app) as client:
        headers = _setup_admin(client)

        metrics = client.get("/api/v1/system/metrics", headers=headers)
        assert metrics.status_code == 200
        body = metrics.json()
        assert body["sqlite_size_bytes"] > 0
        assert "process_rss_bytes" in body
        assert "load_average_1m" in body

        # Create agent #1 and back up
        a1 = client.post(
            "/api/v1/agents",
            headers=headers,
            json={"slug": "keep-me", "name": "Keep Me", "model": "gpt-4o-mini"},
        )
        assert a1.status_code == 201
        bak = client.post("/api/v1/system/backups", headers=headers)
        assert bak.status_code == 201
        bak_name = str(bak.json()["filename"])
        assert bak.json()["integrity_ok"] is True

        # Add agent #2 after backup
        a2 = client.post(
            "/api/v1/agents",
            headers=headers,
            json={"slug": "drop-me", "name": "Drop Me", "model": "gpt-4o-mini"},
        )
        assert a2.status_code == 201
        assert len(client.get("/api/v1/agents", headers=headers).json()) == 2

        # List backups includes the created file
        listed = client.get("/api/v1/system/backups", headers=headers)
        assert listed.status_code == 200
        assert any(b["filename"] == bak_name for b in listed.json())

        # Traversal filename blocked
        bad_restore = client.post(
            "/api/v1/system/backups/..evil.db/restore",
            headers=headers,
        )
        assert bad_restore.status_code in (403, 404)

        # Restore reverts agent #2 and automatically creates a pre-restore safety backup
        restored = client.post(
            f"/api/v1/system/backups/{bak_name}/restore",
            headers=headers,
        )
        assert restored.status_code == 200, restored.text
        assert restored.json()["integrity_ok"] is True
        assert str(restored.json()["safety_backup"]).startswith("pre-restore-")
        assert [a["slug"] for a in client.get("/api/v1/agents", headers=headers).json()] == [
            "keep-me"
        ]

        # Narrow logs:read-only token cannot list/create/restore backups
        tok = client.post(
            "/api/v1/auth/tokens",
            headers=headers,
            json={"name": "Logs Only", "scopes": ["logs:read"]},
        )
        bearer = {"Authorization": f"Bearer {tok.json()['secret_once']}"}
        assert client.get("/api/v1/system/backups", headers=bearer).status_code == 403
        assert client.post("/api/v1/system/backups", headers=bearer).status_code == 403

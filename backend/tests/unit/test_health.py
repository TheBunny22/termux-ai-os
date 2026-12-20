"""Unit and route tests for health endpoints, headers, errors, and SPA fallback."""

from __future__ import annotations

from pathlib import Path

from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.main import create_app


async def test_health_endpoint_returns_ok_and_security_headers(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health")
    assert response.status_code == 200

    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "termux-ai-os"
    assert body["environment"] == "test"
    assert "timestamp" in body

    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert "x-request-id" in response.headers


async def test_liveness_endpoint_returns_minimal_payload(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_request_id_echoes_valid_value_and_replaces_invalid(client: AsyncClient) -> None:
    valid = await client.get("/api/v1/health/live", headers={"X-Request-Id": "req-123_ok"})
    assert valid.headers["x-request-id"] == "req-123_ok"

    invalid = await client.get("/api/v1/health/live", headers={"X-Request-Id": "bad value!"})
    assert invalid.headers["x-request-id"] != "bad value!"


async def test_unknown_api_route_returns_structured_404(client: AsyncClient) -> None:
    response = await client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "NOT_FOUND"
    assert "request_id" in body["error"]


async def test_spa_fallback_serves_index_without_masking_api_404(tmp_path: Path) -> None:
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    (dist_dir / "index.html").write_text("<html><body>Termux AI OS</body></html>", encoding="utf-8")

    settings = Settings(
        _env_file=None,
        env="test",
        serve_frontend=True,
        frontend_dist_dir=dist_dir,
    )
    app = create_app(settings)
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://testserver") as async_client:
        root = await async_client.get("/")
        assert root.status_code == 200
        assert "Termux AI OS" in root.text

        nested = await async_client.get("/agents/new")
        assert nested.status_code == 200
        assert "Termux AI OS" in nested.text

        api_missing = await async_client.get("/api/v1/missing")
        assert api_missing.status_code == 404
        assert api_missing.json()["error"]["code"] == "NOT_FOUND"

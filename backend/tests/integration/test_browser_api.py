"""Integration tests for /api/v1/browser search and fetch endpoints."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from tests.integration.test_run_reliability import _console


async def test_browser_requires_auth_and_validates_url(tmp_path: Path) -> None:
    async with _console(tmp_path) as (_app, c, _agent_id):
        bad_scheme = await c.post("/api/v1/browser/fetch", json={"url": "file:///etc/passwd"})
        assert bad_scheme.status_code == 422

        c.cookies.clear()
        unauth = await c.post("/api/v1/browser/search", json={"query": "test"})
        assert unauth.status_code == 401


async def test_browser_search_and_fetch_delegate_to_tool_registry(tmp_path: Path) -> None:
    async with _console(tmp_path) as (app, c, _agent_id):
        calls: list[tuple[str, dict[str, Any]]] = []

        async def fake_search(args: dict[str, Any], _ctx: Any) -> dict[str, Any]:
            calls.append(("search", args))
            return {
                "results": [{"title": "Example", "url": "https://example.com", "snippet": "ok"}]
            }

        async def fake_fetch(args: dict[str, Any], _ctx: Any) -> dict[str, Any]:
            calls.append(("fetch", args))
            return {"url": args["url"], "title": "Example", "content": "Hello browser"}

        app.state.tool_registry._handlers["web_search"] = fake_search
        app.state.tool_registry._handlers["web_fetch"] = fake_fetch

        sr = await c.post("/api/v1/browser/search", json={"query": "ai agents", "max_results": 3})
        assert sr.status_code == 200
        assert sr.json()["results"][0]["title"] == "Example"

        fr = await c.post("/api/v1/browser/fetch", json={"url": "https://example.com"})
        assert fr.status_code == 200
        assert fr.json()["content"] == "Hello browser"
        assert calls == [
            ("search", {"query": "ai agents", "max_results": 3}),
            ("fetch", {"url": "https://example.com"}),
        ]

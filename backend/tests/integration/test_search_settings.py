"""Web search provider and keys that are set in the app instead of in the .env file."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.main import create_app
from app.services.search_settings import SearchSettings
from app.tools.base import ToolExecutionContext
from app.tools.builtins.research import get_research_tools
from tests.integration.test_run_reliability import _console

KEY = "tvly-a-key-that-must-stay-secret"
URL = "/api/v1/settings/secrets"


async def test_keys_are_saved_encrypted_and_never_returned(tmp_path: Path) -> None:
    async with _console(tmp_path) as (app, c, _aid):
        saved = await c.put(f"{URL}/tavily", json={"value": KEY})
        assert saved.status_code == 200
        listed = await c.get(URL)
        assert [s["name"] for s in listed.json() if s["hint"]] == ["tavily"]
        audit = await c.get("/api/v1/audit")
        settings = await c.get("/api/v1/settings")
        assert not any(KEY in r.text for r in (saved, listed, audit, settings))
        with app.state.db.read() as conn:
            assert KEY not in "\n".join(conn.iterdump())

        # A refused value is not repeated in the error message either.
        refused = await c.put(f"{URL}/tavily", json={"value": f"{KEY} with spaces"})
        assert refused.status_code == 422
        assert KEY not in refused.text
        assert (await c.put(f"{URL}/other", json={"value": KEY})).status_code == 422

        # Still there after a restart.
        assert create_app(app.state.settings).state.search_settings._secrets.get(
            "search:tavily"
        ) == (KEY)
        assert (await c.delete(f"{URL}/tavily")).status_code == 204
        assert not any(s["hint"] for s in (await c.get(URL)).json())

        app.state.db.execute("UPDATE users SET role = 'operator';")
        assert (await c.put(f"{URL}/tavily", json={"value": KEY})).status_code == 403
        assert (await c.delete(f"{URL}/tavily")).status_code == 403


async def test_the_tool_uses_the_saved_provider_at_once(tmp_path: Path) -> None:
    seen: list[tuple[str, str]] = []

    def web(request: httpx.Request) -> httpx.Response:
        key = request.headers.get("authorization") or request.headers.get("x-subscription-token")
        seen.append((request.url.host, key or ""))
        return httpx.Response(200, json={"results": [], "web": {"results": []}})

    async with _console(tmp_path) as (app, c, _aid):
        live: SearchSettings = app.state.search_settings
        tools = {
            d.name: h
            for d, h in get_research_tools(
                app.state.settings, live.current, transport=httpx.MockTransport(web)
            )
        }
        ctx = ToolExecutionContext(
            agent_id="a", workspace_dir=tmp_path, timeout_sec=5, max_output_bytes=9999, run_id=None
        )
        await c.put(f"{URL}/tavily", json={"value": KEY})
        change = await c.patch("/api/v1/settings", json={"web_search_provider": "tavily"})
        assert change.status_code == 200, change.text
        await tools["web_search"]({"query": "news"}, ctx)
        assert seen == [("api.tavily.com", f"Bearer {KEY}")]

        # Another provider never gets this key.
        await c.patch("/api/v1/settings", json={"web_search_provider": "brave"})
        with pytest.raises(Exception, match=r"(?i)key"):
            await tools["web_search"]({"query": "news"}, ctx)
        assert len(seen) == 1

        bad = await c.patch("/api/v1/settings", json={"web_search_base_url": "file:///etc/passwd"})
        assert bad.status_code == 422


async def test_env_key_stays_with_its_own_provider(tmp_path: Path) -> None:
    async with _console(tmp_path) as (app, c, _aid):
        env: Settings = app.state.settings.model_copy(
            update={"web_search_provider": "tavily", "web_search_api_key": "env-key"}
        )
        live = SearchSettings(env, app.state.search_settings._system, app.state.secret_store)
        assert live.current().web_search_api_key == "env-key"
        await c.patch("/api/v1/settings", json={"web_search_provider": "brave"})
        assert live.current().web_search_api_key is None

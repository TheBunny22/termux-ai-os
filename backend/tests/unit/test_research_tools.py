"""Unit and security tests for read-only public web research tools."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.domain.errors import AppError
from app.tools.base import ToolExecutionContext
from app.tools.builtins.research import get_research_tools


def _ctx(tmp_path: Path, agent_id: str = "agent-research-1") -> ToolExecutionContext:
    return ToolExecutionContext(
        agent_id=agent_id,
        workspace_dir=tmp_path,
        timeout_sec=10.0,
        max_output_bytes=32768,
        run_id="run-1",
    )


def _tool_map(settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
    return {
        defn.name: (defn, handler)
        for defn, handler in get_research_tools(settings, transport=transport)
    }


async def test_research_tool_definitions_are_low_risk_read_only(tmp_path: Path) -> None:
    settings = Settings(env="test", data_dir=tmp_path)
    tools = _tool_map(settings)
    assert set(tools.keys()) == {"web_search", "web_fetch", "research_search", "github_search"}
    for defn, _ in tools.values():
        assert defn.permission_scope == "web_research:read"
        assert defn.risk_level.value == "low"
        assert defn.source_type.value == "builtin"


async def test_web_search_duckduckgo_parses_results_and_flags_captcha(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "html.duckduckgo.com"
        if "captcha" in str(request.url):
            return httpx.Response(
                200,
                text="<html><body><div class='anomaly-modal'>bot</div></body></html>",
            )
        html = """
        <html><body>
          <div class="result">
            <a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fai">
              Agentic AI News
            </a>
            <a class="result__snippet">Latest verified developments in LLM agents.</a>
          </div>
        </body></html>
        """
        return httpx.Response(200, text=html)

    settings = Settings(env="test", data_dir=tmp_path, web_search_provider="duckduckgo")
    _, web_search = _tool_map(settings, httpx.MockTransport(handler))["web_search"]
    res = await web_search(
        {"query": "agentic AI", "recency": "week", "max_results": 3}, _ctx(tmp_path)
    )
    assert res["trust_level"] == "untrusted_external_data"
    assert res["provider"] == "duckduckgo"
    assert len(res["results"]) == 1
    assert res["results"][0]["url"] == "https://example.com/ai"
    assert res["results"][0]["source"] == "example.com"

    with pytest.raises(RuntimeError, match="anti-bot"):
        await web_search({"query": "captcha test"}, _ctx(tmp_path))


async def test_web_search_tavily_and_brave_and_missing_key(tmp_path: Path) -> None:
    def tavily_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.tavily.com"
        assert request.headers["authorization"] == "Bearer tvly-secret-test"
        body = json.loads(request.content.decode("utf-8"))
        assert body["query"] == "LLM release"
        assert body["time_range"] == "month"
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Official Announcement",
                        "url": "https://official.example/post",
                        "content": "Summary text",
                        "published_date": "2026-12-01",
                    }
                ]
            },
        )

    no_key = Settings(env="test", data_dir=tmp_path, web_search_provider="tavily")
    _, ws_no_key = _tool_map(no_key)["web_search"]
    with pytest.raises(ValueError, match="TERMUX_AI_OS_WEB_SEARCH_API_KEY"):
        await ws_no_key({"query": "LLM"}, _ctx(tmp_path))

    tv_settings = Settings(
        env="test",
        data_dir=tmp_path,
        web_search_provider="tavily",
        web_search_api_key="tvly-secret-test",
    )
    _, ws_tv = _tool_map(tv_settings, httpx.MockTransport(tavily_handler))["web_search"]
    tv_res = await ws_tv({"query": "LLM release", "recency": "month"}, _ctx(tmp_path))
    assert tv_res["provider"] == "tavily"
    assert tv_res["results"][0]["published_date"] == "2026-12-01"

    def brave_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-subscription-token"] == "brave-secret-test"
        return httpx.Response(
            200,
            json={
                "web": {
                    "results": [
                        {
                            "title": "Brave Hit",
                            "url": "https://brave.example/doc",
                            "description": "Doc snippet",
                            "page_age": "2026-12-10",
                        }
                    ]
                }
            },
        )

    br_settings = Settings(
        env="test",
        data_dir=tmp_path,
        web_search_provider="brave",
        web_search_api_key="brave-secret-test",
    )
    _, ws_br = _tool_map(br_settings, httpx.MockTransport(brave_handler))["web_search"]
    br_res = await ws_br({"query": "agent framework"}, _ctx(tmp_path))
    assert br_res["provider"] == "brave"
    assert br_res["results"][0]["url"] == "https://brave.example/doc"


async def test_web_fetch_strips_scripts_blocks_ssrf_and_redirects(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/redirect-internal":
            return httpx.Response(302, headers={"location": "http://127.0.0.1:8000/api/v1/health"})
        if request.url.path == "/binary":
            return httpx.Response(
                200,
                headers={"content-type": "application/octet-stream"},
                content=b"\x00\x01",
            )
        html = (
            "<html><head><title>Research Paper</title>"
            "<link rel='canonical' href='https://docs.example.org/clean'>"
            "<script>alert('xss')</script></head>"
            "<body><h1>Heading</h1><p>Safe body text.</p>"
            "<style>.x{color:red}</style></body></html>"
        )
        return httpx.Response(200, headers={"content-type": "text/html; charset=utf-8"}, text=html)

    settings = Settings(env="test", data_dir=tmp_path)
    _, web_fetch = _tool_map(settings, httpx.MockTransport(handler))["web_fetch"]

    # Direct SSRF targets must be rejected before HTTP is ever sent
    for blocked in (
        "http://127.0.0.1:8000/api/v1/health",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/admin",
        "http://192.168.1.1/",
        "file:///etc/passwd",
        "https://user:pass@example.com/",
    ):
        with pytest.raises(AppError) as exc_info:
            await web_fetch({"url": blocked}, _ctx(tmp_path))
        assert exc_info.value.code == "POLICY_DENIED"

    # Redirect to loopback must be blocked
    with pytest.raises(AppError) as exc_info:
        await web_fetch({"url": "https://docs.example.org/redirect-internal"}, _ctx(tmp_path))
    assert exc_info.value.code == "POLICY_DENIED"

    # Unsupported binary content rejected
    with pytest.raises(ValueError, match="Unsupported content type"):
        await web_fetch({"url": "https://docs.example.org/binary"}, _ctx(tmp_path))

    # Safe HTML stripped of scripts/styles and framed as untrusted data
    res = await web_fetch({"url": "https://docs.example.org/page"}, _ctx(tmp_path))
    assert res["trust_level"] == "untrusted_external_data"
    assert res["title"] == "Research Paper"
    assert res["canonical_url"] == "https://docs.example.org/clean"
    assert "Safe body text." in res["content"]
    assert "alert(" not in res["content"]
    assert "color:red" not in res["content"]


async def test_research_search_arxiv_and_github_search(tmp_path: Path) -> None:
    arxiv_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>http://arxiv.org/abs/2612.00001v1</id>
        <updated>2026-12-18T00:00:00Z</updated>
        <published>2026-12-15T00:00:00Z</published>
        <title>Scaling Agentic Reasoning</title>
        <summary>We study multi-step tool use.</summary>
        <author><name>Ada Lovelace</name></author>
      </entry>
    </feed>"""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "export.arxiv.org":
            return httpx.Response(
                200,
                headers={"content-type": "application/atom+xml"},
                content=arxiv_xml,
            )
        if request.url.path == "/search/repositories":
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "full_name": "org/agent-os",
                            "description": "Agent toolkit",
                            "html_url": "https://github.com/org/agent-os",
                            "stargazers_count": 420,
                            "language": "Python",
                            "updated_at": "2026-12-19T00:00:00Z",
                            "pushed_at": "2026-12-19T00:00:00Z",
                        }
                    ]
                },
            )
        if request.url.path == "/repos/org/agent-os/releases":
            return httpx.Response(
                200,
                json=[
                    {
                        "tag_name": "v1.2.0",
                        "name": "Release 1.2.0",
                        "html_url": "https://github.com/org/agent-os/releases/tag/v1.2.0",
                        "published_at": "2026-12-20T00:00:00Z",
                        "prerelease": False,
                        "body": "Added streaming tool support.",
                    }
                ],
            )
        return httpx.Response(404)

    settings = Settings(env="test", data_dir=tmp_path)
    tools = _tool_map(settings, httpx.MockTransport(handler))
    _, research_search = tools["research_search"]
    _, github_search = tools["github_search"]

    arx = await research_search({"query": "agentic reasoning", "max_results": 2}, _ctx(tmp_path))
    assert arx["source"] == "arxiv"
    assert arx["results"][0]["title"] == "Scaling Agentic Reasoning"
    assert arx["results"][0]["published_date"] == "2026-12-15T00:00:00Z"

    repos = await github_search({"mode": "repositories", "query": "agent"}, _ctx(tmp_path))
    assert repos["results"][0]["kind"] == "repository"
    assert repos["results"][0]["stars"] == 420

    rels = await github_search({"mode": "releases", "repo": "org/agent-os"}, _ctx(tmp_path))
    assert rels["results"][0]["kind"] == "release"
    assert rels["results"][0]["tag_name"] == "v1.2.0"

    with pytest.raises(ValueError, match="owner/name"):
        await github_search({"mode": "releases", "repo": "../../etc/passwd"}, _ctx(tmp_path))


async def test_rate_limit_enforced_per_agent(tmp_path: Path) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html></html>")

    settings = Settings(env="test", data_dir=tmp_path, web_search_rate_limit_per_min=2)
    _, web_search = _tool_map(settings, httpx.MockTransport(handler))["web_search"]
    await web_search({"query": "one"}, _ctx(tmp_path, "agent-rl"))
    await web_search({"query": "two"}, _ctx(tmp_path, "agent-rl"))
    with pytest.raises(ValueError, match="rate limit"):
        await web_search({"query": "three"}, _ctx(tmp_path, "agent-rl"))

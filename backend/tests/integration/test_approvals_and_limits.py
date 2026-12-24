"""A person's OK before a tool runs, and limits on the tokens agents may use."""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.providers.base import ChatMessage, StreamChunk, TokenUsage, ToolCallRequest
from app.security.rbac import DOCUMENTED_TOKEN_SCOPES
from app.services.approvals import needs_approval
from tests.conftest import mark_started
from tests.integration.test_agent_settings import _save
from tests.integration.test_run_reliability import _console, _run, _wait

WRITE = "workspace.write_file"


def _writer(requests: list[list[ChatMessage]]) -> Callable[..., Any]:
    """Asks to write a file, then answers with what the tool returned."""

    async def stream(**kw: Any) -> AsyncIterator[StreamChunk]:
        requests.append(list(kw["messages"]))
        last = kw["messages"][-1]
        if last.role == "tool":
            yield StreamChunk(type="text_delta", delta=last.content)
            return
        call = ToolCallRequest(
            id="1", name=WRITE, arguments={"path": "note.txt", "content": "hello"}
        )
        yield StreamChunk(type="tool_call", tool_call=call)

    return stream


async def _grant(c: Any, agent_id: str, *names: str) -> None:
    granted = await c.put(
        f"/api/v1/agents/{agent_id}/permissions",
        json=[
            {"scope_type": "tool", "resource_id": n, "action": "invoke", "allowed": True}
            for n in names
        ],
    )
    assert granted.status_code == 200


async def _start(c: Any, agent_id: str, text: str = "write it") -> str:
    created = await c.post(f"/api/v1/agents/{agent_id}/runs", json={"input_text": text})
    assert created.status_code == 202, created.text
    return str(created.json()["id"])


async def _pending(c: Any) -> dict[str, Any]:
    for _ in range(200):
        waiting = (await c.get("/api/v1/approvals")).json()
        if waiting:
            return dict(waiting[0])
        await asyncio.sleep(0.02)
    raise AssertionError("no approval was requested")


def test_risk_levels() -> None:
    asks = {
        mode: [needs_approval(mode, risk) for risk in ("low", "medium", "high")]  # type: ignore[arg-type]
        for mode in ("never", "high", "medium", "all")
    }
    assert asks == {
        "never": [False, False, False],
        "high": [False, False, True],
        "medium": [False, True, True],
        "all": [True, True, True],
    }
    assert needs_approval("high", "something new")


@pytest.mark.parametrize("approve", [True, False])
async def test_a_tool_runs_only_after_a_yes(tmp_path: Path, approve: bool) -> None:
    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.stream_with_provider = _writer([])
        await _grant(c, aid, WRITE)
        # The run may take 5 seconds, and waiting for the answer does not count.
        await _save(c, aid, loop={"ask_before": "medium", "timeout_sec": 5})
        note = app.state.settings.workspaces_dir / aid / "note.txt"

        run_id = await _start(c, aid)
        request = await _pending(c)
        assert (request["tool_name"], request["risk_level"]) == (WRITE, "medium")
        assert request["arguments"] == {"path": "note.txt", "content": "hello"}
        assert not note.exists()

        url = f"/api/v1/approvals/{request['id']}"
        assert (await c.post(url, json={})).status_code == 422
        assert (await c.post(url, json={"approve": approve})).status_code == 200
        done = await _wait(c, aid, run_id)
        assert done["status"] == "completed"
        assert note.exists() is approve
        assert ("TOOL_NOT_APPROVED" in done["output_text"]) is not approve
        assert (await c.get("/api/v1/approvals")).json() == []
        assert (await c.post(url, json={"approve": True})).status_code == 404

        audit = (await c.get("/api/v1/audit")).json()
        rows = audit["items"] if isinstance(audit, dict) else audit
        action = "tool.approved" if approve else "tool.refused"
        assert any(r["action"] == action and r["target_id"] == WRITE for r in rows)


async def test_waiting_stops_the_clock_and_no_answer_is_a_no(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.services.approvals.APPROVAL_WAIT_SEC", 5.5)
    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.stream_with_provider = _writer([])
        await _grant(c, aid, WRITE)
        await _save(c, aid, loop={"ask_before": "all", "timeout_sec": 5})
        run_id = await _start(c, aid)
        await _pending(c)
        await asyncio.sleep(5.2)  # longer than the run's own time limit
        done = await _wait(c, aid, run_id)
        assert done["status"] == "completed"
        assert "nobody answered" in done["output_text"]
        assert not (app.state.settings.workspaces_dir / aid / "note.txt").exists()


async def test_cancelling_a_waiting_run_withdraws_the_question(tmp_path: Path) -> None:
    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.stream_with_provider = _writer([])
        await _grant(c, aid, WRITE)
        await _save(c, aid, loop={"ask_before": "medium"})
        run_id = await _start(c, aid)
        await _pending(c)
        await c.post(f"/api/v1/agents/{aid}/runs/{run_id}/cancel")
        assert (await _wait(c, aid, run_id))["status"] == "cancelled"
        assert (await c.get("/api/v1/approvals")).json() == []


async def test_low_risk_and_existing_agents_are_not_interrupted(tmp_path: Path) -> None:
    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.stream_with_provider = _writer([])
        await _grant(c, aid, WRITE)
        config = (await c.get(f"/api/v1/agents/{aid}/intelligence")).json()["config"]
        assert config["loop"]["ask_before"] == "never"
        assert (await _run(c, aid, "write it"))["status"] == "completed"
        await _save(c, aid, loop={"ask_before": "high"})
        assert (await _run(c, aid, "write it"))["status"] == "completed"


async def test_a_token_needs_its_own_right_to_approve(tmp_path: Path) -> None:
    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.stream_with_provider = _writer([])
        await _grant(c, aid, WRITE)
        await _save(c, aid, loop={"ask_before": "medium"})
        run_id = await _start(c, aid)
        request = await _pending(c)
        results = []
        for scopes in (["agents:read", "runs:execute"], ["approvals:decide"]):
            made = await c.post("/api/v1/auth/tokens", json={"name": "bot", "scopes": scopes})
            assert made.status_code == 201, made.text
            bot = httpx.AsyncClient(  # no login cookie, only the token
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
                headers={"Authorization": f"Bearer {made.json()['secret_once']}"},
            )
            for body in (
                {"method": "approval.decide", "params": {"approval_id": request["id"]}},
                {
                    "method": "approval.decide",
                    "params": {"approval_id": request["id"], "approve": True},
                },
            ):
                rpc = await bot.post("/api/v1/rpc", json={"jsonrpc": "2.0", "id": 1, **body})
                results.append(rpc.json().get("error", {}).get("code"))
            await bot.aclose()
        # Not allowed twice, then a request without an answer, then a real yes.
        assert results == [-32002, -32002, results[2], None]
        assert results[2] is not None
        assert (await _wait(c, aid, run_id))["status"] == "completed"


def test_every_scope_an_endpoint_asks_for_can_be_given_to_a_token() -> None:
    used: set[str] = set()
    for source in (Path(__file__).parents[2] / "app" / "api").rglob("*.py"):
        text = source.read_text(encoding="utf-8")
        used |= set(re.findall(r'require_scope\("([^"]+)"\)', text))
        used |= set(re.findall(r'": "([a-z]+:[a-z]+)"', text))
    assert used <= DOCUMENTED_TOKEN_SCOPES
    assert {"approvals:decide", "agents:write", "runs:execute"} <= used


# ── Token limits ────────────────────────────────────────────────────────────


def _hungry(calls: list[int], usage: TokenUsage | None) -> Callable[..., Any]:
    """Uses up tokens in every reply and never stops asking for tools."""

    async def stream(**kw: Any) -> AsyncIterator[StreamChunk]:
        calls.append(1)
        if usage is not None:
            yield StreamChunk(type="usage", usage=usage)
        if kw["tools"]:
            call = ToolCallRequest(id=str(len(calls)), name="time.now", arguments={"n": len(calls)})
            yield StreamChunk(type="tool_call", tool_call=call)
        else:
            yield StreamChunk(type="text_delta", delta="done")

    return stream


@pytest.mark.parametrize(
    ("usage", "limit", "expected"),
    [
        (TokenUsage(total_tokens=100), 250, 3),
        (TokenUsage(prompt_tokens=60, completion_tokens=40), 250, 3),
        (None, 1, 1),  # no numbers from the provider: counted by text length
    ],
)
async def test_a_run_stops_at_its_token_limit(
    tmp_path: Path, usage: TokenUsage | None, limit: int, expected: int
) -> None:
    calls: list[int] = []
    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.stream_with_provider = _hungry(calls, usage)
        await _grant(c, aid, "time.now")
        await _save(
            c, aid, loop={"max_tokens_per_run": limit, "max_iterations": 20, "max_tool_calls": 20}
        )
        run = await _run(c, aid, "go")
        assert (run["status"], run["error_code"]) == ("failed", "TOKEN_LIMIT")
        assert len(calls) == expected


async def test_daily_limits_for_one_agent_and_for_all(tmp_path: Path) -> None:
    calls: list[int] = []
    usage = TokenUsage(total_tokens=100)
    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.stream_with_provider = _hungry(calls, usage)
        agent = (await c.get(f"/api/v1/agents/{aid}")).json()
        other = (
            await c.post(
                "/api/v1/agents",
                json={
                    "slug": "other",
                    "name": "Other",
                    "model": "m",
                    "provider_id": agent["provider_id"],
                },
            )
        ).json()["id"]
        mark_started(app, other)

        await _save(c, aid, loop={"max_tokens_per_day": 100})
        assert (await _run(c, aid, "first"))["status"] == "completed"
        refused = await _run(c, aid, "second")
        assert (refused["status"], refused["error_code"]) == ("failed", "TOKEN_LIMIT")
        assert (await _run(c, other, "mine is separate"))["status"] == "completed"

        # Yesterday's use does not count today.
        app.state.db.execute("UPDATE agent_runs SET created_at = '2020-01-01T00:00:00.000Z';")
        assert (await _run(c, aid, "next day"))["status"] == "completed"

        saved = await c.patch("/api/v1/settings", json={"daily_token_limit": 150})
        assert saved.status_code == 200, saved.text
        assert (await _run(c, other, "still below"))["status"] == "completed"
        refused = await _run(c, other, "too much")
        assert "All agents together" in refused["error_message"]
        assert len(calls) == 4

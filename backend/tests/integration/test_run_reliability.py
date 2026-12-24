"""Regression tests for run reliability defects F-01..F-05."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.dependencies import SESSION_COOKIE_NAME
from app.core.history import repair_tool_pairs
from app.main import create_app
from app.providers.base import ChatMessage, CompletionRequest, StreamChunk, ToolCallRequest
from app.providers.openai_adapter import OpenAIAdapter
from app.providers.openai_compatible import _serialize_openai_messages
from app.schemas.runs import RunCreateRequest
from tests.integration.test_chat_runs import (
    _create_provider_and_agent,
    _settings,
    _setup_admin,
)

_TERMINAL = {"completed", "failed", "cancelled", "timed_out"}


@asynccontextmanager
async def _console(tmp_path: Path) -> AsyncIterator[tuple[FastAPI, AsyncClient, str]]:
    app = create_app(_settings(tmp_path))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c:
        c.headers["X-CSRF-Token"] = await _setup_admin(c)
        _pid, agent_id = await _create_provider_and_agent(c, dict(c.headers))
        yield app, c, agent_id


async def _run(c: AsyncClient, agent_id: str, text: str) -> dict[str, Any]:
    created = await c.post(f"/api/v1/agents/{agent_id}/runs", json={"input_text": text})
    assert created.status_code == 202, created.text
    return await _wait(c, agent_id, str(created.json()["id"]))


async def _wait(c: AsyncClient, agent_id: str, run_id: str) -> dict[str, Any]:
    body: dict[str, Any] = {}
    for _ in range(250):
        body = (await c.get(f"/api/v1/agents/{agent_id}/runs/{run_id}")).json()
        if body["status"] in _TERMINAL:
            break
        await asyncio.sleep(0.02)
    return body


async def test_f01_history_and_message_list_keep_most_recent(tmp_path: Path) -> None:
    sent: list[ChatMessage] = []

    async def fake_stream(**kw: Any) -> AsyncIterator[StreamChunk]:
        sent[:] = kw["messages"]
        yield StreamChunk(type="text_delta", delta="ok")

    async with _console(tmp_path) as (app, c, aid):
        repo = app.state.run_service._runs
        app.state.provider_service.stream_with_provider = fake_stream
        seed = (await _run(c, aid, "first question"))["id"]
        for i in range(110):
            repo.append_message(
                agent_id=aid, run_id=seed, role="user", content=f"note {i} " + "x" * 400
            )

        assert (await _run(c, aid, "latest question"))["status"] == "completed"

        user_texts = [m.content for m in sent if m.role == "user"]
        assert user_texts[-2].startswith("note 109 ")
        assert user_texts[-1] == "latest question"
        assert not any(t.startswith("note 0 ") for t in user_texts)

        listed = [m["content"] for m in (await c.get(f"/api/v1/agents/{aid}/messages")).json()]
        assert len(listed) == 100
        assert [m.split(" x")[0] for m in listed[-3:]] == ["note 109", "latest question", "ok"]


async def test_f02_unexpected_errors_never_strand_runs(tmp_path: Path) -> None:
    async def broken_stream(**_kw: Any) -> AsyncIterator[StreamChunk]:
        yield StreamChunk(type="text_delta", delta="partial")
        raise ValueError("internal detail that must not leak")

    async def good_stream(**_kw: Any) -> AsyncIterator[StreamChunk]:
        yield StreamChunk(type="text_delta", delta="ok")

    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.stream_with_provider = broken_stream
        failed = await _run(c, aid, "trigger")
        assert failed["status"] == "failed"
        assert failed["error_code"] == "INTERNAL_ERROR"
        assert failed["output_text"] == "partial"
        assert "internal detail" not in str(failed)

        # Failures while preparing the run (outside the streaming loop) are covered too.
        core = app.state.agent_core_service
        original = core.get_effective_config

        def broken_config(_agent_id: str) -> None:
            raise RuntimeError("bad config")

        core.get_effective_config = broken_config
        failed = await _run(c, aid, "trigger setup failure")
        assert (failed["status"], failed["error_code"]) == ("failed", "INTERNAL_ERROR")
        core.get_effective_config = original

        # The agent still has capacity for new work.
        app.state.provider_service.stream_with_provider = good_stream
        assert (await _run(c, aid, "again"))["status"] == "completed"


async def test_f02_cancel_before_first_step_is_finalized(tmp_path: Path) -> None:
    async with _console(tmp_path) as (app, c, aid):
        principal = app.state.auth_service.authenticate_session(
            c.cookies[SESSION_COOKIE_NAME], ip_address=None, request_id=None
        )
        service = app.state.run_service
        # No await in between: the run task is cancelled before it ever executes.
        created = service.create_run(principal, aid, RunCreateRequest(input_text="hi"))
        service.cancel_run(principal, aid, created.id)
        assert (await _wait(c, aid, created.id))["status"] == "cancelled"


async def test_f03_prior_tool_results_are_paired_with_their_calls(tmp_path: Path) -> None:
    requests: list[list[ChatMessage]] = []

    async def fake_stream(**kw: Any) -> AsyncIterator[StreamChunk]:
        messages = list(kw["messages"])
        requests.append(messages)
        if messages[-1].role == "user" and messages[-1].content.startswith("use tool"):
            # Same provider call ID in both runs, as some providers do.
            call = ToolCallRequest(id="call_0", name="time.now", arguments={})
            yield StreamChunk(type="tool_call", tool_call=call)
        else:
            yield StreamChunk(type="text_delta", delta=f"answer {len(requests)}")

    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.stream_with_provider = fake_stream
        grant = {"scope_type": "tool", "resource_id": "time.now", "action": "invoke"}
        url = f"/api/v1/agents/{aid}/permissions"
        assert (await c.put(url, json=[{**grant, "allowed": True}])).status_code == 200

        await _run(c, aid, "use tool once")
        await _run(c, aid, "use tool twice")
        assert (await _run(c, aid, "follow up"))["status"] == "completed"

        wire = _serialize_openai_messages(CompletionRequest(model="m", messages=requests[-1]))
        seen_ids: list[str] = []
        for i, msg in enumerate(wire):
            if msg["role"] == "tool":
                assert msg["tool_call_id"] in [t["id"] for t in wire[i - 1]["tool_calls"]]
                seen_ids.append(msg["tool_call_id"])
        assert len(seen_ids) == len(set(seen_ids)) == 2

        # Once the tool is revoked, no tool traffic is replayed at all.
        assert (await c.put(url, json=[])).status_code == 200
        await _run(c, aid, "no tools now")
        assert not any(m.role == "tool" or m.tool_calls for m in requests[-1])


def test_f03_repair_drops_halves_split_by_trimming() -> None:
    call = ToolCallRequest(id="a", name="t")
    unanswered = ToolCallRequest(id="b", name="t")
    orphan = ChatMessage(role="tool", content="lost", tool_call_id="gone")
    assistant = ChatMessage(role="assistant", tool_calls=[call, unanswered])
    result = ChatMessage(role="tool", content="r", tool_call_id="a")
    user = ChatMessage(role="user", content="u")

    repaired = repair_tool_pairs([orphan, user, assistant, result, user])
    assert [m.role for m in repaired] == ["user", "assistant", "tool", "user"]
    assert [t.id for t in repaired[1].tool_calls or []] == ["a"]
    assert repair_tool_pairs([assistant, user]) == [user]


async def test_f04_cancel_flag_is_not_queried_per_token(tmp_path: Path) -> None:
    async def long_stream(**_kw: Any) -> AsyncIterator[StreamChunk]:
        for _ in range(500):
            yield StreamChunk(type="text_delta", delta="x")

    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.stream_with_provider = long_stream
        repo = app.state.run_service._runs
        original = repo.is_cancel_requested
        checks = 0

        def counting(run_id: str) -> bool:
            nonlocal checks
            checks += 1
            return bool(original(run_id))

        repo.is_cancel_requested = counting
        done = await _run(c, aid, "long answer")
        assert done["output_text"] == "x" * 500
        assert checks < 50


async def test_f04_cancel_still_stops_an_active_stream(tmp_path: Path) -> None:
    async def endless_stream(**_kw: Any) -> AsyncIterator[StreamChunk]:
        while True:
            yield StreamChunk(type="text_delta", delta="x")
            await asyncio.sleep(0.01)

    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.stream_with_provider = endless_stream
        created = await c.post(f"/api/v1/agents/{aid}/runs", json={"input_text": "go"})
        run_id = str(created.json()["id"])
        await asyncio.sleep(0.1)
        # Flag set only in the database: the periodic check must still notice it.
        assert app.state.run_service._runs.request_cancel(run_id)
        assert (await _wait(c, aid, run_id))["status"] == "cancelled"


async def _stream_against(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch, responses: list[httpx.Response]
) -> tuple[int, list[StreamChunk]]:
    """Stream through the real gateway and OpenAI adapter with canned HTTP replies."""
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return responses[min(calls, len(responses)) - 1]

    service = app.state.provider_service
    adapter = OpenAIAdapter(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(service, "_adapter_for", lambda *_a: adapter)
    monkeypatch.setattr("app.services.provider_service._STREAM_BACKOFF_BASE_SEC", 0.0)
    provider_id = str(service._repo.list_providers()[0]["id"])
    chunks = [
        chunk
        async for chunk in service.stream_with_provider(
            provider_id=provider_id,
            model="m",
            messages=[ChatMessage(role="user", content="hi")],
            temperature=0.2,
            max_tokens=16,
            max_retries=2,
        )
    ]
    return calls, chunks


async def test_f05_stream_retries_only_transient_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ok = 'data: {"choices":[{"delta":{"content":"hello"}}]}\n\ndata: [DONE]\n\n'

    async with _console(tmp_path) as (app, _c, _aid):
        calls, chunks = await _stream_against(
            app, monkeypatch, [httpx.Response(503), httpx.Response(200, text=ok)]
        )
        assert calls == 2
        assert [c.type for c in chunks] == ["text_delta", "done"]

        # Bounded: a persistent outage surfaces exactly one error.
        calls, chunks = await _stream_against(app, monkeypatch, [httpx.Response(429)])
        assert calls == 3
        assert [c.error_code for c in chunks] == ["PROVIDER_RATE_LIMITED"]

        # Bad credentials are permanent and must not be retried.
        calls, chunks = await _stream_against(app, monkeypatch, [httpx.Response(401)])
        assert calls == 1
        assert [c.error_code for c in chunks] == ["PROVIDER_AUTH_ERROR"]


async def test_f05_stream_never_retries_after_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = 0

    class DroppingAdapter:
        async def stream(self, *_a: Any, **_kw: Any) -> AsyncIterator[StreamChunk]:
            nonlocal calls
            calls += 1
            yield StreamChunk(type="text_delta", delta="half")
            yield StreamChunk(type="error", error_code="PROVIDER_ERROR", retryable=True)

    async with _console(tmp_path) as (app, c, aid):
        monkeypatch.setattr(
            app.state.provider_service, "_adapter_for", lambda *_a: DroppingAdapter()
        )
        failed = await _run(c, aid, "hi")
        assert (failed["status"], failed["output_text"], calls) == ("failed", "half", 1)

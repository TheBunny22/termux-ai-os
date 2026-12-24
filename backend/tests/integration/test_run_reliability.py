"""Regression tests for run reliability defects F-01..F-05."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.dependencies import SESSION_COOKIE_NAME
from app.main import create_app
from app.providers.base import ChatMessage, StreamChunk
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
        for i in range(110):
            repo.append_message(agent_id=aid, run_id=None, role="user", content=f"note {i}")

        app.state.provider_service.stream_with_provider = fake_stream
        assert (await _run(c, aid, "latest question"))["status"] == "completed"

        user_texts = [m.content for m in sent if m.role == "user"]
        assert user_texts[-2:] == ["note 109", "latest question"]
        assert "note 0" not in user_texts

        listed = [m["content"] for m in (await c.get(f"/api/v1/agents/{aid}/messages")).json()]
        assert len(listed) == 100
        assert listed[-3:] == ["note 109", "latest question", "ok"]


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

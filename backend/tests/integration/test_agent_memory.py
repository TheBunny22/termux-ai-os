"""Memory recall, conflict handling, and credential filtering."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from app.core.memory_manager import contains_potential_secret
from app.providers.base import ChatMessage, StreamChunk
from app.tools.base import ToolExecutionContext
from tests.integration.test_run_reliability import _console, _run

FACTS = [
    ("which port does the database use", "The database runs on port 5433"),
    ("when is falcon due", "The Falcon project is due on 14 March"),
    ("who receives the weekly report", "Weekly report goes to Priya on Friday"),
    ("how long do we keep a backup", "Backups are kept for 30 days"),
    ("समय सीमा क्या है", "प्रोजेक्ट की समय सीमा 14 मार्च है"),
]


async def test_recall_finds_the_right_fact_among_many(tmp_path: Path) -> None:
    async with _console(tmp_path) as (app, _c, aid):
        core = app.state.agent_core_service

        def store(content: str, importance: float, kind: str = "long_term") -> None:
            core.store_memory_internal(
                agent_id=aid, memory_type=kind, content=content, importance=importance
            )

        def recall(query: str, **kw: Any) -> list[str]:
            found = core.retrieve_relevant_memories(agent_id=aid, query=query, limit=3, **kw)
            return [m.content for m in found]

        # Facts rank below more important filler, so only a full search can reach them.
        for _query, fact in FACTS:
            store(fact, 0.3)
        for i in range(220):
            store(f"filler entry {i}", 0.45, "episodic")

        for query, fact in FACTS:
            assert recall(query)[0] == fact
        assert recall("hello") == []

        store("Always answer in British English", 1.0)
        assert recall("hello") == []
        assert recall("hello", include_pinned=True) == ["Always answer in British English"]


async def test_earlier_outcome_reaches_the_model(tmp_path: Path) -> None:
    sent: list[ChatMessage] = []

    async def fake_stream(**kw: Any) -> AsyncIterator[StreamChunk]:
        sent[:] = kw["messages"]
        yield StreamChunk(type="text_delta", delta="We chose CockroachDB.")

    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.stream_with_provider = fake_stream
        await _run(c, aid, "Decide which database we should use")
        await _run(c, aid, "Remind me of the database")
        # The same chat already holds that turn, so its automatic record is not sent twice.
        assert not any("<memory_context" in m.content for m in sent)

        await c.post(f"/api/v1/agents/{aid}/conversations")
        await _run(c, aid, "Remind me of the database")
        block = next(m.content for m in sent if "<memory_context" in m.content)
        assert "CockroachDB" in block


async def test_outdated_memory_can_be_replaced_but_pinned_is_kept(tmp_path: Path) -> None:
    async with _console(tmp_path) as (app, _c, aid):
        store = app.state.tool_registry.get_handler("memory_store")
        ctx = ToolExecutionContext(aid, tmp_path, timeout_sec=5, max_output_bytes=65536)
        dark = await store({"content": "User prefers dark mode in the dashboard"}, ctx)
        light = await store({"content": "User prefers light mode in the dashboard"}, ctx)
        assert [s["id"] for s in light["similar"]] == [dark["id"]]

        core = app.state.agent_core_service
        again = await store(
            {"content": "User prefers light mode in the dashboard", "replaces": dark["id"]}, ctx
        )
        assert again["replaced"] is True
        found = core.retrieve_relevant_memories(agent_id=aid, query="dashboard mode")
        assert [m.content for m in found] == ["User prefers light mode in the dashboard"]

        pinned = await store({"content": "Dashboard mode is locked", "importance": 1.0}, ctx)
        kept = await store({"content": "Dashboard mode is open", "replaces": pinned["id"]}, ctx)
        assert kept["replaced"] is False


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("User asked how to reset a password", False),
        ("The password is required at login", False),
        ("Token budget is 8000 per run", False),
        ("password: hunter2", True),
        ("my password is hunter2", True),
        ("the password is correcthorse", True),
        ("password hunter2 works", True),
        ("use sk-abcdef123456", True),
        ("api_key=abc12345", True),
        ("password: [REDACTED]", False),
    ],
)
def test_only_credential_values_are_refused(text: str, secret: bool) -> None:
    assert contains_potential_secret(text) is secret

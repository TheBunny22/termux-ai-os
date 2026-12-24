"""Search by meaning: recall, vector upkeep, fallbacks, and the provider adapters."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.core.intelligence import AgentIntelligenceConfig
from app.domain.errors import AppError
from app.providers.anthropic_adapter import AnthropicAdapter
from app.providers.base import ChatMessage, StreamChunk
from app.providers.gemini_adapter import GeminiAdapter
from app.providers.openai_adapter import OpenAIAdapter
from app.services import memory_embedder
from tests.integration.test_run_reliability import _console, _run

DIET = "User is vegetarian"
PORT = "The database runs on port 5433"
QUESTION = "what food can I order"  # Shares no word with DIET.
_TOPICS = {"vegetarian": 0, "food": 0, "database": 1, "theme": 2}


class FakeEmbedder:
    """Texts on the same topic point the same way; unknown topics match nothing."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    async def __call__(
        self, *, provider_id: str, model: str, texts: list[str]
    ) -> list[list[float]]:
        self.calls.append(list(texts))
        vectors = []
        for text in texts:
            vector = [0.0, 0.0, 0.0, 0.1]
            for word, axis in _TOPICS.items():
                if word in text.lower():
                    vector[axis] = 1.0
            vectors.append(vector if any(vector[:3]) else [0.0] * 4)
        return vectors


async def _enable(c: AsyncClient, aid: str, model: str = "embed-small") -> None:
    config = AgentIntelligenceConfig()
    config.memory.embedding_model = model
    res = await c.put(f"/api/v1/agents/{aid}/intelligence", json={"config": config.model_dump()})
    assert res.status_code == 200, res.text


def _store(app: FastAPI, aid: str, *facts: str) -> list[str]:
    core = app.state.agent_core_service
    return [
        core.store_memory_internal(agent_id=aid, memory_type="long_term", content=fact).id
        for fact in facts
    ]


async def _recall(app: FastAPI, aid: str, query: str) -> list[str]:
    found = await app.state.agent_core_service.recall_memories(agent_id=aid, query=query)
    return [m.content for m in found]


async def test_paraphrase_is_found_only_with_an_embedding_model(tmp_path: Path) -> None:
    sent: list[ChatMessage] = []

    async def fake_stream(**kw: Any) -> AsyncIterator[StreamChunk]:
        sent[:] = kw["messages"]
        yield StreamChunk(type="text_delta", delta="ok")

    async with _console(tmp_path) as (app, c, aid):
        embed = FakeEmbedder()
        app.state.provider_service.embed_with_provider = embed
        app.state.provider_service.stream_with_provider = fake_stream
        _store(app, aid, DIET, PORT)

        assert await _recall(app, aid, QUESTION) == []
        assert embed.calls == []  # Off by default: nothing leaves the device.

        await _enable(c, aid)
        assert await _recall(app, aid, QUESTION) == [DIET]
        assert (await _recall(app, aid, "which port"))[0] == PORT  # Keywords still work.
        assert await _recall(app, aid, "hello") == []

        found = await c.post(f"/api/v1/agents/{aid}/memory/search", json={"query": QUESTION})
        assert [m["content"] for m in found.json()] == [DIET]
        await _run(c, aid, QUESTION)
        assert any(DIET in m.content for m in sent)


async def test_vectors_are_reused_and_refreshed(tmp_path: Path) -> None:
    async with _console(tmp_path) as (app, c, aid):
        embed = FakeEmbedder()
        app.state.provider_service.embed_with_provider = embed
        await _enable(c, aid)
        assert await _recall(app, aid, QUESTION) == []
        assert embed.calls == []  # No memories, so no request.

        ids = _store(app, aid, DIET, PORT)
        await _recall(app, aid, QUESTION)
        await _recall(app, aid, QUESTION)
        assert [len(call) for call in embed.calls] == [3, 1]

        edited = {"content": "Dark theme preferred"}
        res = await c.patch(f"/api/v1/agents/{aid}/memory/{ids[0]}", json=edited)
        assert res.status_code == 200, res.text
        assert await _recall(app, aid, QUESTION) == []
        assert embed.calls[-1] == ["Dark theme preferred", QUESTION]

        await _enable(c, aid, "embed-large")
        await _recall(app, aid, QUESTION)
        assert len(embed.calls[-1]) == 3

        # More memories than one request holds are all embedded.
        _store(app, aid, *(f"filler {i}" for i in range(150)))
        await _recall(app, aid, QUESTION)
        assert sum(len(call) for call in embed.calls[-3:]) == 151


async def test_vectors_stay_with_their_agent(tmp_path: Path) -> None:
    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.embed_with_provider = FakeEmbedder()
        agent = (await c.get(f"/api/v1/agents/{aid}")).json()
        payload = {
            "slug": "other-agent",
            "name": "Other",
            "description": "x",
            "model": "m",
            "provider_id": agent["provider_id"],
        }
        other = (await c.post("/api/v1/agents", json=payload)).json()["id"]
        await _enable(c, aid)
        await _enable(c, other)
        _store(app, aid, DIET)
        assert await _recall(app, aid, QUESTION) == [DIET]
        assert await _recall(app, other, QUESTION) == []


async def _slow(**_kw: Any) -> list[list[float]]:
    await asyncio.sleep(5)
    return []


async def _unsupported(**_kw: Any) -> list[list[float]]:
    raise AppError("EMBEDDINGS_UNSUPPORTED", "No embeddings.", status_code=400)


@pytest.mark.parametrize("embed", [_slow, _unsupported])
async def test_provider_trouble_falls_back_to_keywords(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, embed: Callable[..., Any]
) -> None:
    monkeypatch.setattr(memory_embedder, "_TIMEOUT_SEC", 0.05)
    async with _console(tmp_path) as (app, c, aid):
        app.state.provider_service.embed_with_provider = embed
        await _enable(c, aid)
        _store(app, aid, DIET, PORT)
        assert await _recall(app, aid, "which database port") == [PORT]


async def test_openai_embeddings_request_and_order() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/embeddings"
        assert request.headers["authorization"] == "Bearer sk-test"
        body = json.loads(request.content)
        assert (body["model"], body["input"]) == ("embed-small", ["a", "b"])
        rows = [{"index": 1, "embedding": [2]}, {"index": 0, "embedding": [1]}]
        return httpx.Response(200, json={"data": rows})

    adapter = OpenAIAdapter(transport=httpx.MockTransport(handler), max_retries=0)
    vectors = await adapter.embed(
        ["a", "b"], model="embed-small", base_url="https://api.openai.com/v1", api_key="sk-test"
    )
    assert vectors == [[1.0], [2.0]]


async def test_gemini_embeddings_request() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1beta/models/gemini-embedding-001:batchEmbedContents"
        first = json.loads(request.content)["requests"][0]
        assert first == {
            "model": "models/gemini-embedding-001",
            "content": {"parts": [{"text": "a"}]},
        }
        return httpx.Response(200, json={"embeddings": [{"values": [1]}, {"values": [2]}]})

    adapter = GeminiAdapter(transport=httpx.MockTransport(handler), max_retries=0)
    vectors = await adapter.embed(
        ["a", "b"],
        model="models/gemini-embedding-001",
        base_url="https://generativelanguage.googleapis.com",
        api_key="k",
    )
    assert vectors == [[1.0], [2.0]]


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"data": None},
        {"data": [{"index": 0, "embedding": [1]}]},
        {"data": [{"embedding": []}, {"embedding": [1]}]},
        {"data": [{"embedding": ["x"]}, {"embedding": [1]}]},
        {"data": ["a", "b"]},
    ],
)
async def test_malformed_embeddings_are_rejected(body: dict[str, Any]) -> None:
    transport = httpx.MockTransport(lambda _r: httpx.Response(200, json=body))
    adapter = OpenAIAdapter(transport=transport, max_retries=0)
    with pytest.raises(AppError) as err:
        await adapter.embed(["a", "b"], model="m", base_url="https://api.openai.com", api_key="k")
    assert err.value.code == "PROVIDER_ERROR"


async def test_provider_without_embeddings_says_so() -> None:
    with pytest.raises(AppError) as err:
        await AnthropicAdapter().embed(["a"], model="m", base_url="https://x.test", api_key="k")
    assert err.value.code == "EMBEDDINGS_UNSUPPORTED"

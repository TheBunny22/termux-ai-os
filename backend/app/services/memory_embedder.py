"""Optional search by meaning: embeds memories with the agent's own provider."""

from __future__ import annotations

import asyncio
import logging
import math
from array import array
from operator import mul

from app.db.repositories.agent_core import AgentCoreRepository
from app.db.repositories.agents import AgentRepository
from app.services.provider_service import ProviderService

logger = logging.getLogger("app.services.memory_embedder")

_BATCH_SIZE = 64
_TEXT_CHARS = 4000
# Below the 10 second limit of the memory tools, so a slow provider never fails them.
_TIMEOUT_SEC = 6.0


def _unit_vector(values: list[float]) -> array[float]:
    norm = math.sqrt(sum(v * v for v in values)) or 1.0
    return array("f", (v / norm for v in values))


def _similarity(a: array[float], b: array[float]) -> float:
    return sum(map(mul, a, b)) if len(a) == len(b) else 0.0


class MemoryEmbedder:
    def __init__(
        self,
        repo: AgentCoreRepository,
        agent_repo: AgentRepository,
        provider_service: ProviderService,
    ) -> None:
        self._repo = repo
        self._agents = agent_repo
        self._providers = provider_service

    async def similarities(self, agent_id: str, model: str, query: str) -> dict[str, float]:
        """Cosine similarity of ``query`` to each embedded memory, by memory ID.

        Memories without a current vector are embedded first. Any failure returns what is
        available, or nothing, so the caller falls back to keyword search.

        ponytail: compares every vector in Python, about 30 ms at the default 300 memories.
        Use a vector index if agents keep many thousands.
        """
        agent = self._agents.get_agent(agent_id)
        if agent is None or not agent["provider_id"] or not query.strip():
            return {}
        provider_id = str(agent["provider_id"])
        key = f"{provider_id}:{model}"
        query_vector: array[float] | None = None
        try:
            async with asyncio.timeout(_TIMEOUT_SEC):
                while True:
                    pending = self._repo.memories_without_vector(agent_id, key, _BATCH_SIZE)
                    if query_vector is not None and not pending:
                        break
                    if not pending and not self._repo.has_vectors(agent_id, key):
                        return {}
                    texts = [str(row["content"])[:_TEXT_CHARS] for row in pending]
                    if query_vector is None:
                        texts.append(query[:_TEXT_CHARS])
                    vectors = [
                        _unit_vector(v)
                        for v in await self._providers.embed_with_provider(
                            provider_id=provider_id, model=model, texts=texts
                        )
                    ]
                    if query_vector is None:
                        query_vector = vectors.pop()
                    self._repo.save_vectors(
                        key,
                        [
                            (str(row["id"]), str(row["content_hash"]), vector.tobytes())
                            for row, vector in zip(pending, vectors, strict=True)
                        ],
                    )
        except Exception as exc:
            logger.warning("Memory embedding failed: %s.", type(exc).__name__)
        if query_vector is None:
            return {}
        result: dict[str, float] = {}
        for row in self._repo.list_vectors(agent_id, key):
            result[str(row["memory_id"])] = _similarity(query_vector, array("f", row["vector"]))
        return result

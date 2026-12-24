"""NVIDIA provider adapter."""

from __future__ import annotations

import time

import httpx

from app.domain.enums import ProviderType
from app.domain.errors import AppError
from app.providers.base import ProviderTestResult
from app.providers.openai_compatible import OpenAICompatibleAdapter

_KEY_CHECK_MODELS = 5


class NvidiaAdapter(OpenAICompatibleAdapter):
    """Adapter for NVIDIA's hosted models (https://integrate.api.nvidia.com/v1)."""

    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        allow_private: bool = False,
        max_retries: int = 2,
    ) -> None:
        super().__init__(
            ProviderType.NVIDIA,
            transport=transport,
            allow_private=allow_private,
            max_retries=max_retries,
        )

    async def test_connection(
        self,
        *,
        base_url: str,
        api_key: str,
        timeout_sec: float = 15.0,
    ) -> ProviderTestResult:
        """Check the key too: NVIDIA lists its models to anyone, even with a wrong key."""
        started = time.monotonic()

        def result(ok: bool, message: str, count: int | None = None) -> ProviderTestResult:
            return ProviderTestResult(
                status="ok" if ok else "error",
                latency_ms=int((time.monotonic() - started) * 1000),
                message=message,
                model_count=count,
            )

        try:
            models = await self.list_models(
                base_url=base_url, api_key=api_key, timeout_sec=timeout_sec
            )
        except AppError as exc:
            return result(False, exc.message)
        status = await self._key_status([m.id for m in models], base_url, api_key, timeout_sec)
        if status in (401, 403):
            return result(
                False,
                f"NVIDIA refused this key ({status}). Create a key on build.nvidia.com, and check "
                "that your NVIDIA account may use the public API endpoints.",
            )
        if status in (200, 400, 422):
            return result(True, f"Key accepted ({len(models)} model(s) available).", len(models))
        return result(
            True,
            f"NVIDIA answers ({len(models)} model(s) available), but the key could not be checked. "
            "Set a default model and verify it.",
            len(models),
        )

    async def _key_status(
        self, model_ids: list[str], base_url: str, api_key: str, timeout_sec: float
    ) -> int | None:
        """Status of a chat request without messages, which checks the key but writes no text."""
        # Models that cannot chat answer 404 before the key is checked.
        likely_chat_first = sorted(model_ids, key=lambda m: not m.startswith("nvidia/nemotron"))
        try:
            async with self._client(base_url, timeout_sec) as client:
                for model in likely_chat_first[:_KEY_CHECK_MODELS]:
                    response = await client.post(
                        "/chat/completions",
                        headers=self._headers(api_key),
                        json={"model": model, "messages": [], "max_tokens": 1},
                    )
                    if response.status_code != 404:
                        return response.status_code
        except httpx.HTTPError:
            pass
        return None

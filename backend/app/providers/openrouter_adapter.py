"""OpenRouter provider adapter."""

from __future__ import annotations

import httpx

from app.domain.enums import ProviderType
from app.providers.openai_compatible import OpenAICompatibleAdapter


class OpenRouterAdapter(OpenAICompatibleAdapter):
    """Adapter for OpenRouter's unified API (https://openrouter.ai/api/v1)."""

    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        allow_private: bool = False,
        max_retries: int = 2,
    ) -> None:
        super().__init__(
            ProviderType.OPENROUTER,
            extra_headers={"X-Title": "Termux AI OS"},
            transport=transport,
            allow_private=allow_private,
            max_retries=max_retries,
        )

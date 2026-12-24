"""Registry of interchangeable model provider adapters."""

from __future__ import annotations

from app.domain.enums import ProviderType
from app.providers.anthropic_adapter import AnthropicAdapter
from app.providers.base import ProviderAdapter
from app.providers.custom_adapter import CustomProviderAdapter
from app.providers.deepseek_adapter import DeepSeekAdapter
from app.providers.gemini_adapter import GeminiAdapter
from app.providers.llamacpp_adapter import LlamaCppAdapter
from app.providers.nvidia_adapter import NvidiaAdapter
from app.providers.openai_adapter import OpenAIAdapter
from app.providers.opencode_adapter import OpenCodeAdapter
from app.providers.openrouter_adapter import OpenRouterAdapter


class ProviderRegistry:
    """Lookup registry decoupling services from specific SDKs or wire protocols."""

    def __init__(self) -> None:
        self._adapters: dict[ProviderType, ProviderAdapter] = {}

    def register(self, adapter: ProviderAdapter) -> None:
        self._adapters[adapter.provider_type] = adapter

    def get(self, provider_type: ProviderType) -> ProviderAdapter:
        adapter = self._adapters.get(provider_type)
        if adapter is None:
            raise KeyError(f"No provider adapter registered for '{provider_type.value}'.")
        return adapter

    def types(self) -> list[ProviderType]:
        return list(self._adapters.keys())


def create_default_provider_registry(*, allow_private: bool = False) -> ProviderRegistry:
    """Register all standard Termux AI OS provider adapters."""
    registry = ProviderRegistry()
    registry.register(OpenAIAdapter(allow_private=allow_private))
    registry.register(GeminiAdapter(allow_private=allow_private))
    registry.register(OpenRouterAdapter(allow_private=allow_private))
    registry.register(DeepSeekAdapter(allow_private=allow_private))
    registry.register(AnthropicAdapter(allow_private=allow_private))
    registry.register(NvidiaAdapter(allow_private=allow_private))
    registry.register(OpenCodeAdapter(allow_private=allow_private))
    registry.register(CustomProviderAdapter(allow_private=allow_private))
    registry.register(LlamaCppAdapter())
    return registry

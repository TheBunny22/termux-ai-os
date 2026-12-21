"""Pydantic schemas for provider metadata, manual models, and write-only secret rotation."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.domain.enums import ProviderType

CustomProtocol = Literal["openai_compatible", "anthropic_compatible"]
AuthMode = Literal["bearer", "x_api_key", "basic", "none"]


class CustomModelSpec(BaseModel):
    """Manually registered model entry stored under provider options_json."""

    id: str = Field(min_length=1, max_length=160)
    name: str = Field(default="", max_length=160)
    context_window: int | None = Field(default=None, ge=256, le=4_000_000)
    max_output_tokens: int | None = Field(default=None, ge=1, le=256_000)
    supports_streaming: bool = True
    supports_tools: bool = False
    enabled: bool = True


class ProviderCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    provider_type: ProviderType
    base_url: str = Field(min_length=8, max_length=512)
    default_model: str | None = Field(default=None, max_length=160)
    enabled: bool = True
    options: dict[str, Any] = Field(default_factory=dict)


class ProviderUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    base_url: str | None = Field(default=None, min_length=8, max_length=512)
    default_model: str | None = Field(default=None, max_length=160)
    enabled: bool | None = None
    options: dict[str, Any] | None = None


class ProviderSecretWriteRequest(BaseModel):
    api_key: str = Field(min_length=4, max_length=512)


class ProviderTestRequest(BaseModel):
    verify_inference: bool = False
    model: str | None = Field(default=None, max_length=160)


class ProviderResponse(BaseModel):
    """Safe provider metadata response — NEVER exposes ciphertext or plaintext keys."""

    id: str
    name: str
    provider_type: ProviderType
    base_url: str
    default_model: str | None = None
    enabled: bool
    options: dict[str, Any]
    has_secret: bool
    masked_hint: str | None = None
    secret_updated_at: str | None = None
    last_test_status: Literal["untested", "ok", "error"]
    last_test_at: str | None = None
    last_test_error: str | None = None
    created_at: str
    updated_at: str


class ModelInfoResponse(BaseModel):
    id: str
    name: str
    provider_type: ProviderType
    context_window: int | None = None
    source: Literal["discovered", "manual"] = "discovered"
    supports_streaming: bool | None = None
    supports_tools: bool | None = None


class ProviderTestResponse(BaseModel):
    provider_id: str
    status: Literal["ok", "error"]
    latency_ms: int
    message: str
    model_count: int | None = None
    inference_verified: bool = False

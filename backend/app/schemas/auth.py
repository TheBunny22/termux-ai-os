"""Pydantic schemas for auth, sessions, and scoped API tokens."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.domain.enums import UserRole


class SetupStatusResponse(BaseModel):
    needs_setup: bool


class SetupRequest(BaseModel):
    bootstrap_token: str = Field(min_length=8, max_length=256)
    username: str = Field(min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9._-]+$")
    password: str = Field(min_length=10, max_length=256)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=10, max_length=256)


class UserResponse(BaseModel):
    id: str
    username: str
    role: UserRole
    is_active: bool
    last_login_at: str | None = None
    created_at: str


class AuthSessionResponse(BaseModel):
    user: UserResponse
    csrf_token: str | None = None
    auth_type: str


class SessionSummary(BaseModel):
    id: str
    user_agent: str | None = None
    ip_address: str | None = None
    expires_at: str
    last_seen_at: str
    created_at: str
    is_current: bool = False


class CreateApiTokenRequest(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    scopes: list[str] = Field(min_length=1, max_length=20)
    expires_at: str | None = None

    @field_validator("expires_at")
    @classmethod
    def _validate_expires_at(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        try:
            datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("expires_at must be a valid ISO-8601 timestamp.") from exc
        return cleaned


class ApiTokenResponse(BaseModel):
    id: str
    name: str
    token_prefix: str
    scopes: list[str]
    expires_at: str | None = None
    last_used_at: str | None = None
    revoked_at: str | None = None
    created_at: str


class CreatedApiTokenResponse(BaseModel):
    token: ApiTokenResponse
    secret_once: str

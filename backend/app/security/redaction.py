"""Centralized secret redaction for logs, errors, and diagnostic payloads."""

from __future__ import annotations

import re

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bsk-or-v1-[A-Za-z0-9_-]{8,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
    re.compile(r"\btao_[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"(?i)((?:api[_-]?key|authorization|password|token|secret)\s*[:=]\s*['\"]?)([^\s'\",;}]+)"),
)


def redact_text(value: str, extra_secrets: tuple[str, ...] = ()) -> str:
    """Scrub likely API keys, bearer tokens, cookies, and explicit secret strings."""
    sanitized = value
    for secret in extra_secrets:
        if secret and len(secret) >= 4:
            sanitized = sanitized.replace(secret, "[REDACTED]")
    for pattern in _SECRET_PATTERNS:
        if pattern.groups >= 2:
            sanitized = pattern.sub(r"\1[REDACTED]", sanitized)
        elif pattern.groups == 1:
            sanitized = pattern.sub(r"\1[REDACTED]", sanitized)
        else:
            sanitized = pattern.sub("[REDACTED]", sanitized)
    return sanitized


def redact_mapping(data: dict[str, object]) -> dict[str, object]:
    """Recursively redact sensitive keys/values inside structured log metadata."""
    sensitive_keys = {"password", "secret", "api_key", "token", "authorization", "cookie"}
    result: dict[str, object] = {}
    for key, val in data.items():
        if key.lower() in sensitive_keys:
            result[key] = "[REDACTED]"
        elif isinstance(val, str):
            result[key] = redact_text(val)
        elif isinstance(val, dict):
            result[key] = redact_mapping(val)
        else:
            result[key] = val
    return result

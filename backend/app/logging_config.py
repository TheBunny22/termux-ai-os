"""Structured JSON logging with automatic secret redaction."""

from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime

from app.security.redaction import redact_text


class RedactingJsonFormatter(logging.Formatter):
    """Emit compact single-line JSON logs safe for Termux journal/file rotation."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": redact_text(record.getMessage()),
        }
        if hasattr(record, "request_id"):
            payload["request_id"] = getattr(record, "request_id")
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(level: str = "INFO") -> None:
    """Configure root app logging once with redacted JSON output."""
    root = logging.getLogger("app")
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    if root.handlers:
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(RedactingJsonFormatter())
    root.addHandler(handler)
    root.propagate = False

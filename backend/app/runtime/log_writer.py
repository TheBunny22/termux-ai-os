"""Bounded rotating JSONL log persistence for agent worker output."""

from __future__ import annotations

import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from app.db.connection import utc_now_iso
from app.security.redaction import redact_mapping, redact_text

_MAX_BYTES = 5 * 1024 * 1024  # 5 MB per file
_BACKUP_COUNT = 3


class AgentLogWriter:
    """Writes redacted structured JSONL logs with strict size rotation per agent."""

    def __init__(self, logs_root: Path) -> None:
        self._logs_root = logs_root / "agents"
        self._loggers: dict[str, logging.Logger] = {}

    def _get_logger(self, agent_id: str) -> logging.Logger:
        existing = self._loggers.get(agent_id)
        if existing is not None:
            return existing

        agent_dir = self._logs_root / agent_id
        agent_dir.mkdir(parents=True, exist_ok=True)
        log_file = agent_dir / "worker.jsonl"

        logger = logging.getLogger(f"termux_ai_os.agent_file.{agent_id}")
        logger.setLevel(logging.DEBUG)
        logger.propagate = False
        if not logger.handlers:
            handler = RotatingFileHandler(
                filename=str(log_file),
                maxBytes=_MAX_BYTES,
                backupCount=_BACKUP_COUNT,
                encoding="utf-8",
            )
            handler.setFormatter(logging.Formatter("%(message)s"))
            logger.addHandler(handler)
        self._loggers[agent_id] = logger
        return logger

    def write(
        self,
        agent_id: str,
        *,
        level: str,
        source: str,
        message: str,
        process_id: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        record = {
            "timestamp": utc_now_iso(),
            "level": level,
            "source": source,
            "agent_id": agent_id,
            "process_id": process_id,
            "message": redact_text(message)[:4096],
            "payload": redact_mapping(payload or {}),
        }
        self._get_logger(agent_id).info(json.dumps(record, ensure_ascii=False))

    def close(self) -> None:
        for logger in self._loggers.values():
            for handler in list(logger.handlers):
                handler.close()
                logger.removeHandler(handler)
        self._loggers.clear()

"""NDJSON IPC message schemas and framing rules between supervisor and agent worker."""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, Field

MAX_IPC_FRAME_BYTES = 1_048_576  # 1 MiB hard cap per frame
IPC_PROTOCOL_VERSION = 1


class AllowedToolSpec(BaseModel):
    """Explicitly granted tool metadata passed to an isolated agent worker."""

    name: str
    scope_type: str
    action: str


class WorkerInitPayload(BaseModel):
    """Safe, secret-free configuration snapshot delivered on startup."""

    agent_id: str
    process_id: str
    slug: str
    name: str
    provider_id: str | None = None
    model: str
    system_prompt: str
    workspace_dir: str
    heartbeat_interval_sec: int = Field(ge=2, le=120)
    max_concurrent_runs: int = Field(ge=1, le=10)
    max_tool_steps: int = Field(ge=1, le=25)
    run_timeout_sec: int = Field(default=120, ge=5, le=1800)
    temperature: float = Field(ge=0.0, le=2.0)
    max_tokens: int = Field(ge=64, le=128000)
    allowed_tools: list[AllowedToolSpec] = Field(default_factory=list)


class IpcMessage(BaseModel):
    """Canonical NDJSON envelope for supervisor <-> worker communication."""

    type: Literal[
        "init",
        "heartbeat.ack",
        "run.cancel",
        "shutdown",
        "ready",
        "heartbeat",
        "log",
        "goodbye",
    ]
    protocol_version: int = IPC_PROTOCOL_VERSION
    payload: dict[str, Any] = Field(default_factory=dict)


def encode_frame(msg_type: str, payload: dict[str, Any] | None = None) -> bytes:
    """Serialize one NDJSON message and enforce the frame-size cap."""
    message = IpcMessage.model_validate({"type": msg_type, "payload": payload or {}})
    raw = (message.model_dump_json() + "\n").encode("utf-8")
    if len(raw) > MAX_IPC_FRAME_BYTES:
        raise ValueError(f"IPC frame exceeds max size ({len(raw)} > {MAX_IPC_FRAME_BYTES} bytes).")
    return raw


def decode_frame(line: bytes) -> IpcMessage:
    """Parse and strictly validate a single NDJSON IPC line."""
    if len(line) > MAX_IPC_FRAME_BYTES:
        raise ValueError("Inbound IPC frame exceeds maximum allowed size.")
    data = json.loads(line.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("IPC frame must be a JSON object.")
    return IpcMessage.model_validate(data)

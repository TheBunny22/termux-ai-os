"""Swappable agent runtime interface and driver registry."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from pathlib import Path

from app.runtime.protocol import IpcMessage, WorkerInitPayload

MessageCallback = Callable[[IpcMessage], Awaitable[None]]
LogCallback = Callable[[str, str], Awaitable[None]]


class RuntimeProcessHandle(ABC):
    """Abstract handle representing one running isolated agent instance."""

    @property
    @abstractmethod
    def pid(self) -> int | None:
        """OS process ID if backed by a local process."""

    @property
    @abstractmethod
    def returncode(self) -> int | None:
        """Exit code once terminated, else None."""

    @abstractmethod
    async def send(self, msg_type: str, payload: dict[str, object] | None = None) -> None:
        """Send a typed IPC message to the agent instance."""

    @abstractmethod
    async def wait(self, timeout_sec: float | None = None) -> int | None:
        """Wait for exit up to ``timeout_sec`` returning exit code or None on timeout."""

    @abstractmethod
    async def terminate(self) -> None:
        """Request polite OS termination (SIGTERM / terminate)."""

    @abstractmethod
    async def kill(self) -> None:
        """Force-kill the agent's isolated process/group only."""

    @abstractmethod
    async def close(self) -> None:
        """Release IPC pipes and reader tasks cleanly."""


class AgentRuntimeDriver(ABC):
    """Pluggable driver contract enabling alternate agent frameworks later."""

    @property
    @abstractmethod
    def driver_name(self) -> str:
        """Unique registry identifier for this runtime driver."""

    @abstractmethod
    async def spawn(
        self,
        *,
        init_payload: WorkerInitPayload,
        workspace_dir: Path,
        on_message: MessageCallback,
        on_stderr: LogCallback,
    ) -> RuntimeProcessHandle:
        """Launch an isolated agent instance and begin streaming IPC/logs."""


class RuntimeRegistry:
    """Registry of named agent runtime drivers."""

    def __init__(self) -> None:
        self._drivers: dict[str, AgentRuntimeDriver] = {}

    def register(self, driver: AgentRuntimeDriver) -> None:
        self._drivers[driver.driver_name] = driver

    def get(self, name: str) -> AgentRuntimeDriver:
        driver = self._drivers.get(name)
        if driver is None:
            raise KeyError(f"Runtime driver '{name}' is not registered.")
        return driver

    def names(self) -> list[str]:
        return sorted(self._drivers.keys())

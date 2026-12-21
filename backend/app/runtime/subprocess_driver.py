"""Subprocess NDJSON runtime driver (cross-platform: Windows, Linux, Android/Termux)."""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

from app.runtime.interface import (
    AgentRuntimeDriver,
    LogCallback,
    MessageCallback,
    RuntimeProcessHandle,
)
from app.runtime.protocol import MAX_IPC_FRAME_BYTES, WorkerInitPayload, decode_frame, encode_frame

_BACKEND_ROOT = Path(__file__).resolve().parents[2]
_SAFE_PASSTHROUGH_ENV = ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TMP", "TEMP")


def build_scrubbed_worker_env(
    agent_id: str, process_id: str, workspace_dir: Path
) -> dict[str, str]:
    """Construct a minimal env exposing ZERO control-plane or provider secrets."""
    env: dict[str, str] = {}
    for key in _SAFE_PASSTHROUGH_ENV:
        val = os.environ.get(key)
        if val:
            env[key] = val

    env["HOME"] = str(workspace_dir)
    env["LANG"] = "C.UTF-8"
    env["LC_ALL"] = "C.UTF-8"
    env["PYTHONUTF8"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONPATH"] = str(_BACKEND_ROOT)
    env["TERMUX_AI_OS_WORKER"] = "1"
    env["TERMUX_AI_OS_AGENT_ID"] = agent_id
    env["TERMUX_AI_OS_PROCESS_ID"] = process_id
    return env


class SubprocessHandle(RuntimeProcessHandle):
    """Thread-pumped Popen wrapper compatible with every asyncio event loop."""

    def __init__(
        self,
        proc: subprocess.Popen[bytes],
        loop: asyncio.AbstractEventLoop,
        on_message: MessageCallback,
        on_stderr: LogCallback,
    ) -> None:
        self._proc = proc
        self._loop = loop
        self._on_message = on_message
        self._on_stderr = on_stderr
        self._write_lock = threading.Lock()
        self._closed = False

        self._stdout_thread = threading.Thread(target=self._pump_stdout, daemon=True)
        self._stderr_thread = threading.Thread(target=self._pump_stderr, daemon=True)
        self._stdout_thread.start()
        self._stderr_thread.start()

    @property
    def pid(self) -> int | None:
        return self._proc.pid

    @property
    def returncode(self) -> int | None:
        return self._proc.poll()

    def _schedule(self, coro: Any) -> None:
        if not self._loop.is_closed():
            with contextlib.suppress(RuntimeError):
                asyncio.run_coroutine_threadsafe(coro, self._loop)

    def _pump_stdout(self) -> None:
        stream = self._proc.stdout
        if stream is None:
            return
        try:
            while not self._closed:
                line = stream.readline(MAX_IPC_FRAME_BYTES + 1)
                if not line:
                    break
                try:
                    msg = decode_frame(line)
                except Exception as exc:
                    self._schedule(self._on_stderr("error", f"Malformed worker IPC frame: {exc}"))
                    continue
                self._schedule(self._on_message(msg))
        except OSError:
            pass

    def _pump_stderr(self) -> None:
        stream = self._proc.stderr
        if stream is None:
            return
        try:
            while not self._closed:
                line = stream.readline(8192)
                if not line:
                    break
                text = line.decode("utf-8", errors="replace").rstrip()
                if text:
                    self._schedule(self._on_stderr("warning", text))
        except OSError:
            pass

    async def send(self, msg_type: str, payload: dict[str, object] | None = None) -> None:
        raw = encode_frame(msg_type, payload)

        def _write() -> None:
            stream = self._proc.stdin
            if stream is None or stream.closed:
                raise BrokenPipeError("Worker stdin pipe is closed.")
            with self._write_lock:
                stream.write(raw)
                stream.flush()

        await asyncio.to_thread(_write)

    async def wait(self, timeout_sec: float | None = None) -> int | None:
        def _wait() -> int | None:
            try:
                return self._proc.wait(timeout=timeout_sec)
            except subprocess.TimeoutExpired:
                return None

        return await asyncio.to_thread(_wait)

    async def terminate(self) -> None:
        if self._proc.poll() is not None:
            return
        with contextlib.suppress(OSError):
            if sys.platform != "win32" and self._proc.pid:
                os.killpg(os.getpgid(self._proc.pid), signal.SIGTERM)
            else:
                self._proc.terminate()

    async def kill(self) -> None:
        if self._proc.poll() is not None:
            return
        with contextlib.suppress(OSError):
            if sys.platform != "win32" and self._proc.pid:
                os.killpg(os.getpgid(self._proc.pid), signal.SIGKILL)
            else:
                self._proc.kill()

    async def close(self) -> None:
        self._closed = True
        for pipe in (self._proc.stdin, self._proc.stdout, self._proc.stderr):
            if pipe is not None:
                with contextlib.suppress(OSError):
                    pipe.close()
        await asyncio.to_thread(self._stdout_thread.join, 1.0)
        await asyncio.to_thread(self._stderr_thread.join, 1.0)


class SubprocessRuntimeDriver(AgentRuntimeDriver):
    """Default driver spawning isolated ``python -m app.runtime.worker`` processes."""

    @property
    def driver_name(self) -> str:
        return "subprocess_ndjson"

    async def spawn(
        self,
        *,
        init_payload: WorkerInitPayload,
        workspace_dir: Path,
        on_message: MessageCallback,
        on_stderr: LogCallback,
    ) -> RuntimeProcessHandle:
        workspace_dir.mkdir(parents=True, exist_ok=True)
        env = build_scrubbed_worker_env(
            init_payload.agent_id,
            init_payload.process_id,
            workspace_dir,
        )
        cmd = [
            sys.executable,
            "-m",
            "app.runtime.worker",
            "--agent-id",
            init_payload.agent_id,
            "--process-id",
            init_payload.process_id,
        ]
        popen_kwargs: dict[str, Any] = {
            "stdin": subprocess.PIPE,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "cwd": str(workspace_dir),
            "env": env,
            "shell": False,
        }
        if os.name == "posix":
            popen_kwargs["start_new_session"] = True
        elif os.name == "nt":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)

        proc = subprocess.Popen(cmd, **popen_kwargs)
        loop = asyncio.get_running_loop()
        return SubprocessHandle(proc, loop, on_message, on_stderr)

"""MCP client for SSRF-guarded HTTP and allowlisted stdio servers.

Each operation is one short session: handshake, request, close.
ponytail: a stdio server is started per operation. Keep it running if start-up time or
in-memory server state starts to matter.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from collections.abc import AsyncIterator, Generator
from pathlib import Path
from typing import IO, Any

import httpx

from app.domain.errors import AppError, policy_denied
from app.security.redaction import redact_text
from app.security.url_guard import guarded_transport, validate_outbound_url
from app.tools.constants import ALLOWED_STDIO_COMMANDS, SHELL_META

PROTOCOL_VERSION = "2025-06-18"
_MAX_REPLY_BYTES = 8 * 1024 * 1024
_MAX_TOOL_PAGES = 50
_METHOD_NOT_FOUND = -32601

Message = dict[str, Any]
#: Yields messages to send and is sent each reply (``None`` for notifications).
Conversation = Generator[Message, Any, Any]


def _mcp_error(message: str, code: str = "MCP_ERROR", status_code: int = 502) -> AppError:
    return AppError(code, message, status_code=status_code)


def _request(request_id: int, method: str, params: dict[str, Any]) -> Message:
    return {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}


def _handshake() -> Conversation:
    try:
        yield _request(
            1,
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "termux-ai-os", "version": "1.0.0"},
            },
        )
    except AppError as exc:
        if exc.code != "MCP_UNSUPPORTED":
            raise
        return  # A minimal server without the handshake: just ask it.
    yield {"jsonrpc": "2.0", "method": "notifications/initialized"}


def _list_tools() -> Conversation:
    yield from _handshake()
    tools: list[dict[str, Any]] = []
    params: dict[str, Any] = {}
    for page in range(_MAX_TOOL_PAGES):
        result = yield _request(2 + page, "tools/list", params)
        listed = result.get("tools")
        if isinstance(listed, list):
            tools += [t for t in listed if isinstance(t, dict) and t.get("name")]
        cursor = result.get("nextCursor")
        if not cursor:
            break
        params = {"cursor": cursor}
    return tools


def _call_tool(name: str, arguments: dict[str, Any]) -> Conversation:
    yield from _handshake()
    result = yield _request(2, "tools/call", {"name": name, "arguments": arguments})
    if result.get("isError"):
        content = result.get("content")
        texts = [
            str(part["text"])
            for part in (content if isinstance(content, list) else [])
            if isinstance(part, dict) and part.get("text")
        ]
        raise _mcp_error(" ".join(texts) or "The tool reported an error.", "MCP_TOOL_ERROR")
    return result


def _is_reply(body: object, request_id: int) -> bool:
    """A server may send its own requests, whose ids can equal ours."""
    return isinstance(body, dict) and body.get("id") == request_id and "method" not in body


def _result(body: Message, secrets: tuple[str, ...]) -> dict[str, Any]:
    error = body.get("error")
    if error:
        unsupported = isinstance(error, dict) and error.get("code") == _METHOD_NOT_FOUND
        raise _mcp_error(
            f"MCP error: {redact_text(str(error), extra_secrets=secrets)[:300]}",
            "MCP_UNSUPPORTED" if unsupported else "MCP_ERROR",
        )
    result = body.get("result")
    return result if isinstance(result, dict) else {"value": result}


async def _limited(response: httpx.Response) -> AsyncIterator[bytes]:
    size = 0
    async for chunk in response.aiter_bytes():
        size += len(chunk)
        if size > _MAX_REPLY_BYTES:
            raise _mcp_error("The MCP server's reply is too large.")
        yield chunk


async def _stream_messages(response: httpx.Response) -> AsyncIterator[object]:
    """Decode a server-sent event stream into JSON messages."""
    buffer = b""
    async for chunk in _limited(response):
        *events, buffer = re.split(rb"\r?\n\r?\n", buffer + chunk)
        for event in events:
            data = b"\n".join(
                line[5:].strip() for line in event.splitlines() if line.startswith(b"data:")
            )
            if data:
                yield json.loads(data)


class HttpMcpClient:
    """Streamable HTTP client."""

    def __init__(
        self,
        endpoint: str,
        *,
        timeout_sec: float = 30.0,
        auth_token: str | None = None,
        allow_private: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._endpoint = validate_outbound_url(
            endpoint, allow_private=allow_private, resolve_dns=True
        )
        self._timeout_sec = timeout_sec
        self._secrets = (auth_token,) if auth_token else ()
        self._transport = transport
        self._allow_private = allow_private

    async def _send(self, http: httpx.AsyncClient, message: Message) -> dict[str, Any] | None:
        async with http.stream("POST", self._endpoint, json=message) as response:
            status = response.status_code
            if status in (401, 403):
                raise _mcp_error(f"The MCP server refused access (HTTP {status}). Check its token.")
            if not 200 <= status < 300:
                raise _mcp_error(
                    f"MCP server returned HTTP {status}.",
                    "MCP_UNSUPPORTED" if status in (400, 404, 405) else "MCP_ERROR",
                )
            session_id = response.headers.get("mcp-session-id")
            if session_id:
                http.headers["Mcp-Session-Id"] = session_id
            if "id" not in message:
                return None

            body: object = None
            if response.headers.get("content-type", "").startswith("text/event-stream"):
                async for body in _stream_messages(response):
                    if _is_reply(body, message["id"]):
                        break
            else:
                body = json.loads(b"".join([chunk async for chunk in _limited(response)]))
        if not isinstance(body, dict) or not _is_reply(body, message["id"]):
            raise _mcp_error("The MCP server closed the connection without a valid answer.")
        result = _result(body, self._secrets)
        if message["method"] == "initialize":
            http.headers["MCP-Protocol-Version"] = str(
                result.get("protocolVersion") or PROTOCOL_VERSION
            )
        return result

    async def _run(self, conversation: Conversation) -> Any:
        headers = {"Accept": "application/json, text/event-stream"}
        if self._secrets:
            headers["Authorization"] = f"Bearer {self._secrets[0]}"
        try:
            async with (
                asyncio.timeout(self._timeout_sec),
                httpx.AsyncClient(
                    timeout=httpx.Timeout(self._timeout_sec, connect=min(10.0, self._timeout_sec)),
                    follow_redirects=False,
                    transport=self._transport
                    or guarded_transport(allow_private=self._allow_private),
                    headers=headers,
                ) as http,
            ):
                try:
                    message = next(conversation)
                    while True:
                        try:
                            reply = await self._send(http, message)
                        except AppError as exc:
                            message = conversation.throw(exc)
                        else:
                            message = conversation.send(reply)
                except StopIteration as done:
                    if "Mcp-Session-Id" in http.headers:
                        # Saying goodbye is optional; the result is already here.
                        with contextlib.suppress(httpx.HTTPError):
                            await http.delete(self._endpoint)
                    return done.value
        except TimeoutError:
            raise _mcp_error(
                f"The MCP server did not answer within {self._timeout_sec:.0f} seconds.",
                "MCP_TIMEOUT",
                504,
            ) from None
        except httpx.HTTPError as exc:
            detail = redact_text(str(exc) or type(exc).__name__, extra_secrets=self._secrets)
            raise _mcp_error(f"MCP HTTP request failed: {detail}") from None
        except ValueError:
            raise _mcp_error("The MCP server's answer is not valid JSON.") from None

    async def list_tools(self) -> list[dict[str, Any]]:
        tools: list[dict[str, Any]] = await self._run(_list_tools())
        return tools

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        return await self._run(_call_tool(name, arguments))


class StdioMcpClient:
    """Allowlisted, scrubbed-environment stdio client (shell=False always)."""

    def __init__(
        self,
        command: str,
        args: list[str],
        *,
        timeout_sec: float = 30.0,
        working_dir: Path | None = None,
        env: dict[str, str] | None = None,
    ) -> None:
        if command not in ALLOWED_STDIO_COMMANDS:
            raise policy_denied(f"MCP stdio command '{command}' is not allowlisted.")
        for arg in args:
            if any(ch in arg for ch in SHELL_META):
                raise policy_denied("Shell metacharacters are forbidden in MCP args.")
        self._command = command
        self._args = args
        self._timeout_sec = timeout_sec
        self._working_dir = working_dir
        self._extra_env = env or {}

    def _converse(self, conversation: Conversation) -> Any:
        env = {
            k: v
            for k, v in os.environ.items()
            if k in ("PATH", "SYSTEMROOT", "WINDIR", "TMP", "TEMP", "LANG", "LC_ALL")
        }
        env["PYTHONUTF8"] = "1"
        env.update(self._extra_env)
        secrets = tuple(self._extra_env.values())
        if self._command in ("python", "python3"):
            resolved_bin = sys.executable
        else:
            found = shutil.which(self._command)
            if not found:
                raise policy_denied(f"MCP stdio command '{self._command}' is not installed.")
            resolved_bin = str(Path(found).resolve())
        if self._working_dir is not None:
            self._working_dir.mkdir(parents=True, exist_ok=True)

        # A file, because a full stderr pipe that nobody reads would block the server.
        with tempfile.TemporaryFile() as stderr:
            proc = subprocess.Popen(
                [resolved_bin, *self._args],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=stderr,
                env=env,
                cwd=str(self._working_dir) if self._working_dir is not None else None,
                shell=False,
            )
            assert proc.stdin is not None and proc.stdout is not None
            timed_out = threading.Event()

            def _give_up() -> None:
                timed_out.set()
                proc.kill()

            watchdog = threading.Timer(self._timeout_sec, _give_up)
            watchdog.start()
            try:
                message = next(conversation)
                while True:
                    proc.stdin.write(json.dumps(message).encode("utf-8") + b"\n")
                    proc.stdin.flush()
                    if "id" not in message:
                        message = conversation.send(None)
                        continue
                    try:
                        reply = _result(self._read_reply(proc.stdout, message["id"]), secrets)
                    except AppError as exc:
                        message = conversation.throw(exc)
                    else:
                        message = conversation.send(reply)
            except StopIteration as done:
                return done.value
            except (OSError, EOFError):
                if timed_out.is_set():
                    raise _mcp_error(
                        f"The MCP server did not answer within {self._timeout_sec:.0f} seconds.",
                        "MCP_TIMEOUT",
                        504,
                    ) from None
                proc.kill()
                proc.wait()
                raise _mcp_error(
                    f"The MCP server stopped without an answer.{_last_line(stderr, secrets)}"
                ) from None
            finally:
                watchdog.cancel()
                with contextlib.suppress(OSError):
                    proc.stdin.close()
                try:
                    proc.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                proc.stdout.close()

    @staticmethod
    def _read_reply(stdout: IO[bytes], request_id: int) -> Message:
        while line := stdout.readline(_MAX_REPLY_BYTES):
            try:
                body = json.loads(line)
            except ValueError:
                continue  # Some servers print plain text as well.
            if isinstance(body, dict) and _is_reply(body, request_id):
                return body
        raise EOFError

    async def list_tools(self) -> list[dict[str, Any]]:
        tools: list[dict[str, Any]] = await asyncio.to_thread(self._converse, _list_tools())
        return tools

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        return await asyncio.to_thread(self._converse, _call_tool(name, arguments))


def _last_line(stderr: IO[bytes], secrets: tuple[str, ...]) -> str:
    """The end of the server's error output, which usually names the problem."""
    stderr.seek(max(0, stderr.seek(0, os.SEEK_END) - 4096))
    lines = stderr.read().decode("utf-8", errors="replace").strip().splitlines()
    return f" It printed: {redact_text(lines[-1].strip(), secrets)[:200]}" if lines else ""

"""MCP JSON-RPC 2.0 client supporting SSRF-guarded HTTP and allowlisted stdio."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx

from app.domain.errors import AppError, policy_denied
from app.security.redaction import redact_text
from app.security.url_guard import validate_outbound_url
from app.tools.constants import ALLOWED_STDIO_COMMANDS, SHELL_META


class HttpMcpClient:
    """Hardened stateless HTTP JSON-RPC 2.0 MCP client."""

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
        self._auth_token = auth_token
        self._transport = transport
        self._seq = 1

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self._auth_token:
            headers["Authorization"] = f"Bearer {self._auth_token}"
        return headers

    async def rpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        req_id = self._seq
        self._seq += 1
        payload = {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}
        extra = (self._auth_token,) if self._auth_token else ()
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(self._timeout_sec, connect=min(10.0, self._timeout_sec)),
                follow_redirects=False,
                transport=self._transport,
            ) as client:
                resp = await client.post(self._endpoint, headers=self._headers(), json=payload)
        except httpx.HTTPError as exc:
            raise AppError(
                "MCP_ERROR",
                f"MCP HTTP request failed: {redact_text(str(exc), extra_secrets=extra)}",
                status_code=502,
            ) from None

        if resp.status_code >= 400:
            raise AppError(
                "MCP_ERROR",
                f"MCP server returned HTTP {resp.status_code}.",
                status_code=502,
            )
        body = resp.json()
        if not isinstance(body, dict):
            raise AppError("MCP_ERROR", "MCP server returned invalid JSON-RPC envelope.", 502)
        if body.get("error"):
            err_msg = redact_text(str(body["error"]), extra_secrets=extra)[:300]
            raise AppError("MCP_ERROR", f"MCP error: {err_msg}", status_code=502)
        result = body.get("result")
        return result if isinstance(result, dict) else {"value": result}

    async def list_tools(self) -> list[dict[str, Any]]:
        result = await self.rpc("tools/list")
        tools = result.get("tools", [])
        return [t for t in tools if isinstance(t, dict) and t.get("name")]

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        return await self.rpc("tools/call", {"name": name, "arguments": arguments})


class StdioMcpClient:
    """Allowlisted, scrubbed-environment stdio MCP client (shell=False always)."""

    def __init__(
        self,
        command: str,
        args: list[str],
        *,
        timeout_sec: float = 30.0,
        working_dir: Path | None = None,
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
        self._seq = 1

    async def _exchange(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        req_id = self._seq
        self._seq += 1
        payload = json.dumps(
            {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}
        )
        env = {
            k: v
            for k, v in os.environ.items()
            if k in ("PATH", "SYSTEMROOT", "WINDIR", "TMP", "TEMP", "LANG", "LC_ALL")
        }
        env["PYTHONUTF8"] = "1"
        if self._command in ("python", "python3"):
            resolved_bin = sys.executable
        else:
            found = shutil.which(self._command)
            if not found:
                raise policy_denied(f"MCP stdio command '{self._command}' is not installed.")
            resolved_bin = str(Path(found).resolve())
        cmd = [resolved_bin, *self._args]

        if self._working_dir is not None:
            self._working_dir.mkdir(parents=True, exist_ok=True)
        cwd_arg = str(self._working_dir) if self._working_dir is not None else None

        def _run() -> dict[str, Any]:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                cwd=cwd_arg,
                shell=False,
            )
            try:
                out, _err = proc.communicate(
                    input=(payload + "\n").encode("utf-8"),
                    timeout=self._timeout_sec,
                )
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                raise AppError("MCP_TIMEOUT", "MCP stdio server timed out.", 504) from None
            first_line = out.decode("utf-8", errors="replace").splitlines()[0] if out else ""
            if not first_line:
                raise AppError("MCP_ERROR", "MCP stdio server returned no response.", 502)
            body = json.loads(first_line)
            if not isinstance(body, dict) or body.get("error"):
                raise AppError("MCP_ERROR", "MCP stdio server returned an error.", 502)
            res = body.get("result")
            return res if isinstance(res, dict) else {"value": res}

        return await asyncio.to_thread(_run)

    async def list_tools(self) -> list[dict[str, Any]]:
        result = await self._exchange("tools/list")
        tools = result.get("tools", [])
        return [t for t in tools if isinstance(t, dict) and t.get("name")]

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        return await self._exchange("tools/call", {"name": name, "arguments": arguments})

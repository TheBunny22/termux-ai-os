"""Plugins and MCP servers: standard protocol, saved secrets, and behaviour after a restart."""

from __future__ import annotations

import asyncio
import json
import socket
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.domain.errors import AppError
from app.main import create_app
from app.mcp.client import HttpMcpClient, StdioMcpClient
from app.providers.base import (
    ChatMessage,
    CompletionRequest,
    StreamChunk,
    ToolCallRequest,
    ToolSpec,
)
from tests.integration.test_plugins_mcp import (
    _bootstrap_admin,
    _create_agent,
    _make_settings,
    _write_calc_plugin,
)

TOKEN = "mcp-token-that-must-stay-secret"


@pytest.fixture(autouse=True)
def _public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda _h, port, *_a, **_k: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))
        ],
    )


class StandardServer:
    """Accepts only what the MCP specification (2025-06-18) allows, and streams its answers."""

    def __init__(self) -> None:
        self.online = True
        self.sessions: set[str] = set()
        self.closed: list[str] = []
        self.auth: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if not self.online:
            raise httpx.ConnectError("no network")
        self.auth.append(request.headers.get("authorization", ""))
        session = request.headers.get("mcp-session-id", "")
        if request.method == "DELETE":
            self.closed.append(session)
            return httpx.Response(200)
        accept = request.headers.get("accept", "")
        if "application/json" not in accept or "text/event-stream" not in accept:
            return httpx.Response(406)
        msg = json.loads(request.content)
        if msg["method"] == "initialize":
            assert msg["params"]["clientInfo"]["name"]
            session = f"s{len(self.sessions) + 1}"
            return self._stream(
                msg,
                {"protocolVersion": "2025-03-26", "capabilities": {}},
                {"Mcp-Session-Id": session},
            )
        if not session or request.headers.get("mcp-protocol-version") != "2025-03-26":
            return httpx.Response(400)
        if msg["method"] == "notifications/initialized":
            self.sessions.add(session)
            return httpx.Response(202)
        if session not in self.sessions:
            return httpx.Response(400)
        if msg["method"] == "tools/list":
            if msg["params"].get("cursor") == "page-2":
                return self._stream(msg, {"tools": [{"name": "second"}]})
            return self._stream(msg, {"tools": [{"name": "echo"}], "nextCursor": "page-2"})
        text = msg["params"]["arguments"].get("text")
        if text == "fail":
            return self._stream(
                msg, {"isError": True, "content": [{"type": "text", "text": "disk is full"}]}
            )
        return self._stream(msg, {"content": [{"type": "text", "text": text}]})

    @staticmethod
    def _stream(
        msg: dict[str, Any], result: dict[str, Any], headers: dict[str, str] | None = None
    ) -> httpx.Response:
        # A server request with the same id comes first and must not be taken for the answer.
        noise = {"jsonrpc": "2.0", "id": msg["id"], "method": "ping"}
        reply = {"jsonrpc": "2.0", "id": msg["id"], "result": result}
        body = (
            f": hello\r\n\r\nevent: message\r\ndata: {json.dumps(noise)}\r\n\r\n"
            f"event: message\ndata: {json.dumps(reply)}\n\n"
        )
        return httpx.Response(
            200, text=body, headers={"content-type": "text/event-stream", **(headers or {})}
        )


async def test_http_client_speaks_the_standard_protocol() -> None:
    server = StandardServer()
    client = HttpMcpClient("https://mcp.example.com/mcp", transport=httpx.MockTransport(server))
    assert [t["name"] for t in await client.list_tools()] == ["echo", "second"]
    assert await client.call_tool("echo", {"text": "hi"}) == {
        "content": [{"type": "text", "text": "hi"}]
    }
    assert server.closed == ["s1", "s2"]
    with pytest.raises(AppError, match="disk is full"):
        await client.call_tool("echo", {"text": "fail"})


@pytest.mark.parametrize(
    ("response", "code", "text"),
    [
        (httpx.Response(401), "MCP_ERROR", "Check its token"),
        (httpx.Response(307, headers={"location": "http://10.0.0.1/"}), "MCP_ERROR", "HTTP 307"),
        (httpx.Response(200, text="<html>"), "MCP_ERROR", "not valid JSON"),
        (httpx.Response(200, content=b"x" * (9 * 1024 * 1024)), "MCP_ERROR", "too large"),
    ],
)
async def test_http_client_explains_bad_answers(
    response: httpx.Response, code: str, text: str
) -> None:
    client = HttpMcpClient(
        "https://mcp.example.com/mcp", transport=httpx.MockTransport(lambda _r: response)
    )
    with pytest.raises(AppError, match=text) as caught:
        await client.list_tools()
    assert caught.value.code == code


async def test_http_client_stops_an_endless_stream() -> None:
    class Endless(httpx.AsyncByteStream):
        async def __aiter__(self) -> Any:
            while True:
                yield b": still here\n\n"
                await asyncio.sleep(0.01)

    client = HttpMcpClient(
        "https://mcp.example.com/mcp",
        timeout_sec=0.3,
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(
                200, stream=Endless(), headers={"content-type": "text/event-stream"}
            )
        ),
    )
    with pytest.raises(AppError) as caught:
        await client.list_tools()
    assert caught.value.code == "MCP_TIMEOUT"


# Keeps running after its input closes, as many real servers do, and is noisy on both outputs.
STDIO_SERVER = """
import json, os, sys, time
ready = False
print("starting up", flush=True)
sys.stderr.write("log line\\n" * 20000)
for line in sys.stdin:
    msg = json.loads(line)
    method = msg["method"]
    if method == "notifications/initialized":
        ready = True
        continue
    if method == "initialize":
        result = {"protocolVersion": "2025-06-18", "capabilities": {}}
    elif not ready:
        sys.exit("not initialized")
    elif method == "tools/list":
        result = {"tools": [{"name": "env"}]}
    elif msg["params"]["arguments"].get("crash"):
        sys.exit("cannot use key " + os.environ["DEMO_KEY"])
    elif msg["params"]["arguments"].get("hang"):
        time.sleep(60)
    else:
        result = {"value": os.environ.get("DEMO_KEY")}
    print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}), flush=True)
time.sleep(60)
"""


async def test_stdio_client_speaks_the_standard_protocol(tmp_path: Path) -> None:
    script = tmp_path / "server.py"
    script.write_text(STDIO_SERVER)

    def client(timeout_sec: float = 20) -> StdioMcpClient:
        return StdioMcpClient(
            "python", [script.as_posix()], timeout_sec=timeout_sec, env={"DEMO_KEY": TOKEN}
        )

    started = time.monotonic()
    assert await client().list_tools() == [{"name": "env"}]
    assert await client().call_tool("env", {}) == {"value": TOKEN}
    assert time.monotonic() - started < 15  # does not wait for the server to exit

    with pytest.raises(AppError, match="cannot use key") as caught:
        await client().call_tool("env", {"crash": True})
    assert TOKEN not in caught.value.message
    with pytest.raises(AppError) as caught:
        await client(2).call_tool("env", {"hang": True})
    assert caught.value.code == "MCP_TIMEOUT"


def _wait_for(check: Any) -> Any:
    deadline = time.monotonic() + 10
    while True:
        found = check()
        if found or time.monotonic() > deadline:
            return found
        time.sleep(0.05)


def test_plugins_and_mcp_servers_come_back_after_a_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.mcp.manager._RECONNECT_DELAYS_SEC", (0.0, 0.3, 0.3, 0.3, 0.3))
    settings = _make_settings(tmp_path)
    _write_calc_plugin(settings.plugins_dir)
    server = StandardServer()

    def start() -> TestClient:
        app = create_app(settings)
        app.state.mcp_manager.set_http_transport(httpx.MockTransport(server))
        return TestClient(app)

    with start() as client:
        headers = _bootstrap_admin(client)
        agent_id = _create_agent(client, headers)
        plugin = client.post("/api/v1/plugins/discover", headers=headers).json()[0]
        client.post(f"/api/v1/plugins/{plugin['id']}/enable", headers=headers)
        mcp = client.post(
            "/api/v1/mcp/servers",
            headers=headers,
            json={"name": "std", "transport": "http", "endpoint": "https://mcp.example.com/mcp"},
        ).json()
        url = f"/api/v1/mcp/servers/{mcp['id']}"
        saved = client.put(f"{url}/secret", headers=headers, json={"token": TOKEN})
        assert TOKEN not in saved.text
        assert client.post(f"{url}/connect", headers=headers).status_code == 200
        grants = [
            ("plugin", plugin["id"]),
            ("mcp_server", mcp["id"]),
            ("tool", "calc.add"),
            ("tool", "mcp.std.echo"),
        ]
        granted = client.put(
            f"/api/v1/agents/{agent_id}/permissions",
            headers=headers,
            json=[
                {"scope_type": s, "resource_id": r, "action": "invoke", "allowed": True}
                for s, r in grants
            ],
        )
        assert granted.status_code == 200

    assert TOKEN.encode() not in settings.db_path.read_bytes()
    server.online = False
    server.auth.clear()

    with start() as client:
        headers = _login(client)

        def call(tool: str, arguments: dict[str, Any]) -> httpx.Response:
            return client.post(
                f"/api/v1/agents/{agent_id}/tools/invoke",
                headers=headers,
                json={"tool_name": tool, "arguments": arguments},
            )

        # The plugin is back at once.
        assert client.get(f"/api/v1/plugins/{plugin['id']}").json()["status"] == "loaded"
        assert call("calc.add", {"a": 2, "b": 3}).json()["status"] == "ok"
        # The server is unreachable, and the screen data says so.
        state = _wait_for(lambda: client.get(url).json()["last_error"] and client.get(url).json())
        assert state["status"] == "error"
        assert state["secrets"] == {"token": "••••cret"}
        tools = {t["name"]: t["available"] for t in client.get("/api/v1/tools").json()}
        assert tools["calc.add"] is True and tools["mcp.std.echo"] is False
        # It reconnects by itself, with the saved token, once the network is there.
        server.online = True
        assert _wait_for(lambda: client.get(url).json()["status"] == "connected")
        assert set(server.auth) == {f"Bearer {TOKEN}"}
        assert "hi" in call("mcp.std.echo", {"text": "hi"}).json()["output"]
        # Removing the server removes its token.
        assert client.delete(url, headers=headers).status_code == 204
        db = client.app.state.db  # type: ignore[attr-defined]
        assert db.fetch_all("SELECT id FROM stored_secrets;") == []


def _login(client: TestClient) -> dict[str, str]:
    from tests.conftest import TEST_ADMIN_PASSWORD

    login = client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": TEST_ADMIN_PASSWORD}
    )
    return {"X-CSRF-Token": str(login.json()["csrf_token"])}


def test_a_changed_plugin_stays_off_after_a_restart(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    plugin_dir = _write_calc_plugin(settings.plugins_dir)
    with TestClient(create_app(settings)) as client:
        headers = _bootstrap_admin(client)
        plugin = client.post("/api/v1/plugins/discover", headers=headers).json()[0]
        client.post(f"/api/v1/plugins/{plugin['id']}/enable", headers=headers)
    with (plugin_dir / "plugin.py").open("a") as code:
        code.write("\nraise SystemExit('should never run')\n")
    with TestClient(create_app(settings)) as client:
        _login(client)
        state = client.get(f"/api/v1/plugins/{plugin['id']}").json()
        assert (state["status"], state["enabled"]) == ("error", False)
        assert "integrity" in state["last_error"]


def test_a_stdio_server_gets_only_its_own_variables(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    script = tmp_path / "server.py"
    script.write_text(STDIO_SERVER)
    with TestClient(create_app(settings)) as client:
        headers = _bootstrap_admin(client)
        body = {
            "name": "local",
            "transport": "stdio",
            "endpoint": "python",
            "args": [script.as_posix()],
            "env_keys": ["DEMO_KEY"],
        }
        for bad in ("TERMUX_AI_OS_MASTER_KEY", "termux_ai_os_x", "A B", "X=1"):
            refused = client.post(
                "/api/v1/mcp/servers", headers=headers, json={**body, "env_keys": [bad]}
            )
            assert refused.status_code == 422
        server_id = client.post("/api/v1/mcp/servers", headers=headers, json=body).json()["id"]
        url = f"/api/v1/mcp/servers/{server_id}"
        for payload in ({"token": "x"}, {"token": "x", "env_key": "OTHER"}):
            assert client.put(f"{url}/secret", headers=headers, json=payload).status_code == 422
        saved = client.put(
            f"{url}/secret", headers=headers, json={"token": TOKEN, "env_key": "DEMO_KEY"}
        )
        assert saved.status_code == 200
        assert client.get(url).json()["secrets"] == {"DEMO_KEY": "••••cret"}
        assert client.post(f"{url}/connect", headers=headers).status_code == 200
        manager = client.app.state.mcp_manager  # type: ignore[attr-defined]
        made = manager._make_client(manager._ext.get_mcp_server(server_id))
        assert made._extra_env == {"DEMO_KEY": TOKEN}


async def test_tool_names_are_sent_in_a_form_every_provider_accepts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_app(_make_settings(tmp_path))
    sent: list[CompletionRequest] = []
    long_name = "mcp.server." + "x" * 100

    class Adapter:
        async def stream(self, request: CompletionRequest, **_: Any) -> Any:
            sent.append(request)
            for index, tool in enumerate(request.tools or []):
                yield StreamChunk(
                    type="tool_call", tool_call=ToolCallRequest(id=str(index), name=tool.name)
                )

    service = app.state.provider_service
    monkeypatch.setattr(
        service, "_open_enabled", lambda _id: ({"base_url": "x"}, None, Adapter(), "k")
    )
    names = ["workspace.read_file", "workspace_read_file", long_name, "web_search"]
    earlier = ToolCallRequest(id="1", name="time.now")
    chunks = [
        chunk
        async for chunk in service.stream_with_provider(
            provider_id="p",
            model="m",
            messages=[
                ChatMessage(role="assistant", tool_calls=[earlier]),
                ChatMessage(role="tool", tool_call_id="1", tool_name="time.now", content="12:00"),
                ChatMessage(role="user", content="hi"),
            ],
            temperature=0.2,
            max_tokens=16,
            tools=[ToolSpec(name=name) for name in names],
        )
    ]
    wire = [t.name for t in sent[0].tools or []]
    assert len(set(wire)) == 4
    assert all(len(n) <= 64 and n.replace("_", "").replace("-", "").isalnum() for n in wire)
    calls = sent[0].messages[0].tool_calls or []
    assert [calls[0].name, sent[0].messages[1].tool_name] == ["time_now", "time_now"]
    # The rest of the app keeps using its own names.
    assert [c.tool_call.name for c in chunks if c.tool_call] == names

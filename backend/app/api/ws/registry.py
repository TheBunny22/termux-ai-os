"""Active WebSocket connection registry with caps and immediate revocation close."""

from __future__ import annotations

import asyncio
import contextlib
from collections import defaultdict

from fastapi import WebSocket

MAX_CONNECTIONS_PER_USER = 10
MAX_CONNECTIONS_GLOBAL = 30


class WsConnectionRegistry:
    """Tracks live authenticated WebSockets for caps (4429) and revocation (4401)."""

    def __init__(
        self,
        *,
        max_per_user: int = MAX_CONNECTIONS_PER_USER,
        max_global: int = MAX_CONNECTIONS_GLOBAL,
    ) -> None:
        self._max_per_user = max_per_user
        self._max_global = max_global
        self._all: set[WebSocket] = set()
        self._by_user: dict[str, set[WebSocket]] = defaultdict(set)
        self._by_session: dict[str, set[WebSocket]] = defaultdict(set)
        self._by_token: dict[str, set[WebSocket]] = defaultdict(set)
        self._meta: dict[WebSocket, tuple[str, str | None, str | None]] = {}
        self._bg_tasks: set[asyncio.Task[None]] = set()

    def can_accept(self, user_id: str) -> bool:
        if len(self._all) >= self._max_global:
            return False
        return len(self._by_user.get(user_id, ())) < self._max_per_user

    def register(
        self,
        ws: WebSocket,
        *,
        user_id: str,
        session_id: str | None,
        token_id: str | None,
    ) -> None:
        self._all.add(ws)
        self._by_user[user_id].add(ws)
        if session_id:
            self._by_session[session_id].add(ws)
        if token_id:
            self._by_token[token_id].add(ws)
        self._meta[ws] = (user_id, session_id, token_id)

    def unregister(self, ws: WebSocket) -> None:
        meta = self._meta.pop(ws, None)
        self._all.discard(ws)
        if meta is None:
            return
        user_id, session_id, token_id = meta
        user_set = self._by_user.get(user_id)
        if user_set is not None:
            user_set.discard(ws)
            if not user_set:
                self._by_user.pop(user_id, None)
        if session_id:
            sess_set = self._by_session.get(session_id)
            if sess_set is not None:
                sess_set.discard(ws)
                if not sess_set:
                    self._by_session.pop(session_id, None)
        if token_id:
            tok_set = self._by_token.get(token_id)
            if tok_set is not None:
                tok_set.discard(ws)
                if not tok_set:
                    self._by_token.pop(token_id, None)

    async def _close_sockets(self, sockets: list[WebSocket], reason: str) -> None:
        for ws in sockets:
            self.unregister(ws)
            with contextlib.suppress(Exception):
                await ws.close(code=4401, reason=reason)

    def _schedule_close(self, sockets: list[WebSocket], reason: str) -> None:
        if not sockets:
            return
        try:
            loop = asyncio.get_running_loop()
            task = loop.create_task(self._close_sockets(sockets, reason))
            self._bg_tasks.add(task)
            task.add_done_callback(self._bg_tasks.discard)
        except RuntimeError:
            pass

    def revoke_session(self, session_id: str) -> None:
        self._schedule_close(list(self._by_session.get(session_id, ())), "SESSION_REVOKED")

    def revoke_token(self, token_id: str) -> None:
        self._schedule_close(list(self._by_token.get(token_id, ())), "TOKEN_REVOKED")

    def revoke_user_other_sessions(self, user_id: str, keep_session_id: str | None) -> None:
        targets = [
            ws
            for ws in list(self._by_user.get(user_id, ()))
            if self._meta.get(ws, ("", None, None))[1] != keep_session_id
        ]
        self._schedule_close(targets, "SESSION_REVOKED")

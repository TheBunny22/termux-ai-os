"""Single-use short-lived WebSocket authentication ticket store."""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass

from app.services.principal import Principal

_TICKET_TTL_SEC = 30.0
_MAX_PENDING_TICKETS = 500


@dataclass(frozen=True)
class TicketRecord:
    principal: Principal
    expires_mono: float


class WsTicketStore:
    """In-memory single-use ticket store avoiding long-lived tokens in WS query strings."""

    def __init__(
        self,
        ttl_sec: float = _TICKET_TTL_SEC,
        max_pending: int = _MAX_PENDING_TICKETS,
    ) -> None:
        self._ttl_sec = ttl_sec
        self._max_pending = max_pending
        self._tickets: dict[str, TicketRecord] = {}

    def _prune(self, now: float) -> None:
        expired = [key for key, rec in self._tickets.items() if rec.expires_mono <= now]
        for key in expired:
            self._tickets.pop(key, None)

    def issue(self, principal: Principal) -> tuple[str, int]:
        now = time.monotonic()
        self._prune(now)
        while len(self._tickets) >= self._max_pending:
            oldest = next(iter(self._tickets))
            self._tickets.pop(oldest, None)
        raw = f"wst_{secrets.token_urlsafe(24)}"
        self._tickets[raw] = TicketRecord(
            principal=principal,
            expires_mono=now + self._ttl_sec,
        )
        return raw, int(self._ttl_sec)

    def consume(self, ticket: str) -> Principal | None:
        now = time.monotonic()
        self._prune(now)
        rec = self._tickets.pop(ticket, None)
        if rec is None or rec.expires_mono <= now:
            return None
        return rec.principal

"""Bounded in-process async EventBus for WebSocket live event broadcasting."""

from __future__ import annotations

import asyncio
import uuid
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from app.db.connection import utc_now_iso
from app.security.redaction import redact_mapping


@dataclass(frozen=True)
class DomainEvent:
    id: str
    type: str
    channel: str
    timestamp: str
    payload: dict[str, Any]
    version: int = 1
    sequence: int | None = None

    def to_envelope(self) -> dict[str, Any]:
        envelope: dict[str, Any] = {
            "version": self.version,
            "id": self.id,
            "type": self.type,
            "channel": self.channel,
            "timestamp": self.timestamp,
            "payload": self.payload,
        }
        if self.sequence is not None:
            envelope["sequence"] = self.sequence
        return envelope


class EventSubscription:
    """Bounded queue wrapper preventing slow WS clients from exhausting Termux RAM."""

    def __init__(self, max_queue_size: int = 256) -> None:
        self.id = str(uuid.uuid4())
        self.channels: set[str] = set()
        self.queue: asyncio.Queue[DomainEvent] = asyncio.Queue(maxsize=max_queue_size)
        self.overflowed = False

    def push_nowait(self, event: DomainEvent) -> bool:
        try:
            self.queue.put_nowait(event)
            return True
        except asyncio.QueueFull:
            self.overflowed = True
            return False


class EventBus:
    """Async pub/sub hub connecting services/supervisor to WebSocket subscribers."""

    def __init__(self, max_queue_size: int = 256) -> None:
        self._max_queue_size = max_queue_size
        self._subscribers: dict[str, EventSubscription] = {}
        self._by_channel: dict[str, set[str]] = defaultdict(set)

    def create_subscription(self) -> EventSubscription:
        sub = EventSubscription(max_queue_size=self._max_queue_size)
        self._subscribers[sub.id] = sub
        return sub

    def subscribe(self, sub: EventSubscription, channels: list[str]) -> list[str]:
        added: list[str] = []
        for channel in channels:
            cleaned = channel.strip()
            if not cleaned:
                continue
            sub.channels.add(cleaned)
            self._by_channel[cleaned].add(sub.id)
            added.append(cleaned)
        return added

    def unsubscribe(self, sub: EventSubscription, channels: list[str]) -> None:
        for channel in channels:
            cleaned = channel.strip()
            sub.channels.discard(cleaned)
            bucket = self._by_channel.get(cleaned)
            if bucket is not None:
                bucket.discard(sub.id)
                if not bucket:
                    self._by_channel.pop(cleaned, None)

    def remove_subscription(self, sub: EventSubscription) -> None:
        for channel in list(sub.channels):
            bucket = self._by_channel.get(channel)
            if bucket is not None:
                bucket.discard(sub.id)
                if not bucket:
                    self._by_channel.pop(channel, None)
        sub.channels.clear()
        self._subscribers.pop(sub.id, None)

    def publish(
        self,
        *,
        event_type: str,
        channel: str,
        payload: dict[str, Any],
        version: int = 1,
        sequence: int | None = None,
    ) -> DomainEvent:
        """Publish a redacted event to all subscribers on ``channel``."""
        event = DomainEvent(
            id=f"evt-{uuid.uuid4()}",
            type=event_type,
            channel=channel,
            timestamp=utc_now_iso(),
            payload=redact_mapping(payload),
            version=version,
            sequence=sequence,
        )
        sub_ids = list(self._by_channel.get(channel, ()))
        for sub_id in sub_ids:
            sub = self._subscribers.get(sub_id)
            if sub is not None:
                sub.push_nowait(event)
        return event

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

"""Thread-safe WebSocket event broadcaster for Sunflower live console updates."""

from __future__ import annotations

import asyncio
import threading
from datetime import UTC, datetime
from typing import Any

from fastapi import WebSocket


class EventBus:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._clients: list[tuple[WebSocket, asyncio.AbstractEventLoop]] = []

    def register(self, ws: WebSocket, loop: asyncio.AbstractEventLoop) -> None:
        with self._lock:
            self._clients.append((ws, loop))

    def unregister(self, ws: WebSocket) -> None:
        with self._lock:
            self._clients = [(c, lp) for (c, lp) in self._clients if c is not ws]

    def publish(self, event_type: str, payload: dict[str, Any] | None = None) -> None:
        message = {
            "type": event_type,
            "payload": payload or {},
            "ts": datetime.now(UTC).isoformat(),
        }
        with self._lock:
            snapshot = list(self._clients)

        stale: list[WebSocket] = []
        for ws, loop in snapshot:
            if loop.is_closed():
                stale.append(ws)
                continue
            try:
                future = asyncio.run_coroutine_threadsafe(ws.send_json(message), loop)
                future.result(timeout=2.0)
            except Exception:
                stale.append(ws)

        for ws in stale:
            self.unregister(ws)

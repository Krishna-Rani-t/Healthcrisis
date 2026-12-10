"""Per-client sliding-window rate limiting for mutating API calls and the AI assistant."""

from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict, deque

from app.core.asgi import ASGIApp, Receive, Scope, Send, send_json_error

logger = logging.getLogger("medsupply.http")


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window limiter with bounded memory.

    Suitable for a single Cloud Run instance; behind multiple instances each
    instance enforces its own budget (use Cloud Armor for global limits).
    """

    def __init__(self, limit: int, window_seconds: float = 60.0, max_clients: int = 10_000) -> None:
        self.limit = limit
        self.window = window_seconds
        self.max_clients = max_clients
        self._hits: OrderedDict[str, deque[float]] = OrderedDict()
        self._lock = threading.Lock()

    def is_tracked(self, client_key: str) -> bool:
        """Whether the limiter currently holds a hit window for ``client_key``."""
        with self._lock:
            return client_key in self._hits

    def allow(self, client_key: str, now: float | None = None) -> tuple[bool, int]:
        """Record a hit; return ``(allowed, retry_after_seconds)``."""
        now = time.monotonic() if now is None else now
        with self._lock:
            hits = self._hits.get(client_key)
            if hits is None:
                hits = deque()
                self._hits[client_key] = hits
                if len(self._hits) > self.max_clients:
                    self._hits.popitem(last=False)  # evict least-recently-seen client
            else:
                self._hits.move_to_end(client_key)
            while hits and now - hits[0] >= self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                return False, max(1, int(self.window - (now - hits[0])) + 1)
            hits.append(now)
            return True, 0


class RateLimitMiddleware:
    """Applies per-client limits to mutating API calls and a tighter one to the AI copilot."""

    def __init__(self, app: ASGIApp, general_per_minute: int, copilot_per_minute: int) -> None:
        self.app = app
        self.general = SlidingWindowRateLimiter(general_per_minute)
        self.copilot = SlidingWindowRateLimiter(copilot_per_minute)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") != "POST" or not scope.get("path", "").startswith("/api/"):
            await self.app(scope, receive, send)
            return
        client = scope.get("client")
        client_key = client[0] if client else "anonymous"
        limiter = self.copilot if scope["path"].startswith("/api/copilot") else self.general
        allowed, retry_after = limiter.allow(client_key)
        if not allowed:
            logger.warning("rate_limited", extra={"client": client_key, "path": scope["path"]})
            await send_json_error(
                send, 429, "Too many requests, slow down", [(b"retry-after", str(retry_after).encode())]
            )
            return
        await self.app(scope, receive, send)

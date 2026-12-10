"""Security middleware and helpers.

All middleware here is pure ASGI (no ``BaseHTTPMiddleware``) so it adds
negligible latency and works with streaming responses.
"""

from __future__ import annotations

import hmac
import json
import logging
import threading
import time
import uuid
from collections import OrderedDict, deque
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

from fastapi import Header, HTTPException, Request, status

from app.core.config import Settings

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

logger = logging.getLogger("medsupply.http")

CONTENT_SECURITY_POLICY = "; ".join(
    [
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self' https://fonts.googleapis.com",
        "font-src 'self' https://fonts.gstatic.com",
        "img-src 'self' data:",
        "connect-src 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ]
)
_DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")

BASE_SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"strict-origin-when-cross-origin"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=(), payment=()"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"cross-origin-resource-policy", b"same-origin"),
)
HSTS_HEADER = (b"strict-transport-security", b"max-age=63072000; includeSubDomains")


async def _send_json_error(
    send: Send, status_code: int, detail: str, extra: list[tuple[bytes, bytes]] | None = None
) -> None:
    body = json.dumps({"detail": detail}).encode()
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
    headers.extend(extra or [])
    await send({"type": "http.response.start", "status": status_code, "headers": headers})
    await send({"type": "http.response.body", "body": body})


class SecurityHeadersMiddleware:
    """Adds hardened HTTP headers, a request ID and long-lived caching for hashed assets.

    HSTS and ``upgrade-insecure-requests`` are only sent in production (HTTPS on
    Cloud Run) so local development over plain HTTP keeps working.
    """

    def __init__(self, app: ASGIApp, production: bool = False) -> None:
        self.app = app
        self.production = production
        self.csp = (
            CONTENT_SECURITY_POLICY + "; upgrade-insecure-requests" if production else CONTENT_SECURITY_POLICY
        ).encode()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path: str = scope.get("path", "")
        request_id = uuid.uuid4().hex[:16]
        scope.setdefault("state", {})["request_id"] = request_id

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.extend(BASE_SECURITY_HEADERS)
                headers.append((b"x-request-id", request_id.encode()))
                if self.production:
                    headers.append(HSTS_HEADER)
                if not path.startswith(_DOCS_PATHS):
                    headers.append((b"content-security-policy", self.csp))
                if path.startswith("/assets/"):
                    headers.append((b"cache-control", b"public, max-age=31536000, immutable"))
                elif path.startswith("/api/"):
                    headers.append((b"cache-control", b"no-store"))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)


class BodySizeLimitMiddleware:
    """Rejects request bodies larger than ``max_bytes`` with 413 (DoS protection)."""

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        for name, value in scope.get("headers", []):
            if name == b"content-length":
                try:
                    declared = int(value)
                except ValueError:
                    await _send_json_error(send, 400, "Invalid Content-Length header")
                    return
                if declared > self.max_bytes:
                    await _send_json_error(send, 413, "Request body too large")
                    return

        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise _BodyTooLargeError
            return message

        try:
            await self.app(scope, limited_receive, send)
        except _BodyTooLargeError:
            await _send_json_error(send, 413, "Request body too large")


class _BodyTooLargeError(Exception):
    """Internal signal raised when a streamed body exceeds the limit."""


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
            await _send_json_error(
                send, 429, "Too many requests, slow down", [(b"retry-after", str(retry_after).encode())]
            )
            return
        await self.app(scope, receive, send)


class AccessLogMiddleware:
    """One structured log line per request with latency (Cloud Logging friendly)."""

    def __init__(self, app: ASGIApp, google_cloud_project: str | None = None) -> None:
        self.app = app
        self.project = google_cloud_project

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        start = time.perf_counter()
        status_holder = {"code": 500}

        async def capture_status(message: Message) -> None:
            if message["type"] == "http.response.start":
                status_holder["code"] = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, capture_status)
        finally:
            trace_header = dict(scope.get("headers", [])).get(b"x-cloud-trace-context", b"").decode()
            extra: dict[str, Any] = {
                "httpRequest": {
                    "requestMethod": scope.get("method"),
                    "requestUrl": scope.get("path"),
                    "status": status_holder["code"],
                    "latency": f"{time.perf_counter() - start:.4f}s",
                },
                "request_id": scope.get("state", {}).get("request_id"),
            }
            if trace_header and self.project:
                trace_id = trace_header.split("/", 1)[0]
                extra["logging.googleapis.com/trace"] = f"projects/{self.project}/traces/{trace_id}"
            logger.info("request", extra=extra)


def require_approver(request: Request, x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> None:
    """Dependency guarding approval actions when ``APPROVER_API_KEY`` is configured.

    Uses a constant-time comparison to avoid timing side channels.
    """
    settings: Settings = request.app.state.settings
    expected = settings.approver_api_key
    if not expected:
        return
    if x_api_key is None or not hmac.compare_digest(x_api_key.encode(), expected.encode()):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Approver API key required for this action",
            headers={"WWW-Authenticate": "ApiKey"},
        )

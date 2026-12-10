"""Pure-ASGI HTTP middleware: hardened headers, body-size limit and structured access logs.

Pure ASGI (no ``BaseHTTPMiddleware``) adds negligible latency and works with
streaming responses.
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any

from app.core.asgi import ASGIApp, Message, Receive, Scope, Send, send_json_error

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
                    await send_json_error(send, 400, "Invalid Content-Length header")
                    return
                if declared > self.max_bytes:
                    await send_json_error(send, 413, "Request body too large")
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
            await send_json_error(send, 413, "Request body too large")


class _BodyTooLargeError(Exception):
    """Internal signal raised when a streamed body exceeds the limit."""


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

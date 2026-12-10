"""Security controls: headers, limits, CORS, auth and error hygiene."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.middleware import BodySizeLimitMiddleware
from app.core.rate_limit import SlidingWindowRateLimiter


def test_security_headers_on_every_response(client: TestClient) -> None:
    res = client.get("/api/health")
    headers = res.headers
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"
    assert headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert "script-src 'self'" in headers["content-security-policy"]
    assert headers["cache-control"] == "no-store"
    assert len(headers["x-request-id"]) == 16
    assert "strict-transport-security" not in headers  # only over HTTPS in production


def test_production_adds_hsts_and_disables_docs(make_client) -> None:
    prod = make_client(environment="production", enable_docs=False)
    res = prod.get("/api/health")
    assert "max-age" in res.headers["strict-transport-security"]
    assert "upgrade-insecure-requests" in res.headers["content-security-policy"]
    assert prod.get("/docs").status_code == 404
    assert prod.get("/openapi.json").status_code == 404


def test_docs_are_available_in_development_without_strict_csp(client: TestClient) -> None:
    res = client.get("/docs")
    assert res.status_code == 200
    assert "content-security-policy" not in res.headers


def test_oversized_body_is_rejected(client: TestClient) -> None:
    res = client.post("/api/analysis", content=b"x" * 70_000, headers={"content-type": "application/json"})
    assert res.status_code == 413


def test_invalid_content_length_is_rejected(client: TestClient) -> None:
    res = client.post(
        "/api/analysis", content=b"{}", headers={"content-type": "application/json", "content-length": "abc"}
    )
    assert res.status_code == 400


def test_streamed_body_over_limit_is_rejected() -> None:
    sent: list[dict[str, Any]] = []

    async def app(scope, receive, send):
        while True:
            message = await receive()
            if not message.get("more_body"):
                break

    chunks = [{"type": "http.request", "body": b"a" * 600, "more_body": True}] * 3

    async def receive():
        return chunks.pop(0) if chunks else {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    middleware = BodySizeLimitMiddleware(app, max_bytes=1000)
    asyncio.run(middleware({"type": "http", "headers": []}, receive, send))
    assert sent[0]["status"] == 413


def test_non_http_scopes_pass_through_middleware() -> None:
    called: list[str] = []

    async def app(scope, receive, send):
        called.append(scope["type"])

    async def noop_receive() -> dict[str, Any]:
        return {}

    async def noop_send(message: Any) -> None:
        return None

    asyncio.run(BodySizeLimitMiddleware(app, 10)({"type": "lifespan"}, noop_receive, noop_send))
    assert called == ["lifespan"]


def test_rate_limit_returns_429_with_retry_after(make_client) -> None:
    limited = make_client(rate_limit_per_minute=3, copilot_rate_limit_per_minute=1)
    codes = [limited.post("/api/analysis", json={}).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    blocked = limited.post("/api/analysis", json={})
    assert int(blocked.headers["retry-after"]) >= 1
    assert limited.get("/api/health").status_code == 200  # reads are not limited
    assert limited.post("/api/copilot", json={"question": "status?"}).status_code == 200
    assert limited.post("/api/copilot", json={"question": "status?"}).status_code == 429


def test_rate_limiter_window_slides_and_memory_is_bounded() -> None:
    limiter = SlidingWindowRateLimiter(limit=2, window_seconds=10, max_clients=2)
    assert limiter.allow("a", now=0)[0]
    assert limiter.allow("a", now=1)[0]
    allowed, retry = limiter.allow("a", now=2)
    assert not allowed and retry >= 1
    assert limiter.allow("a", now=11)[0]  # oldest hit expired
    limiter.allow("b", now=12)
    limiter.allow("c", now=13)
    assert not limiter.is_tracked("a")  # least-recently-seen client evicted
    assert limiter.is_tracked("c")


def test_cors_allows_only_configured_origins(client: TestClient) -> None:
    preflight = {"access-control-request-method": "POST"}
    ok = client.options("/api/analysis", headers={"origin": "http://localhost:5173", **preflight})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    evil = client.options("/api/analysis", headers={"origin": "https://evil.example", **preflight})
    assert "access-control-allow-origin" not in evil.headers


def test_trusted_hosts_are_enforced(make_client) -> None:
    strict = make_client(allowed_hosts=("medsupply.example",))
    assert strict.get("/api/health").status_code == 400
    assert strict.get("/api/health", headers={"host": "medsupply.example"}).status_code == 200


def test_approver_key_guards_decisions(make_client) -> None:
    secured = make_client(approver_api_key="s3cret-key")
    assert secured.get("/api/health").json()["approval_auth_required"] is True
    po_id = secured.get("/api/analysis").json()["procurement_recommendations"][0]["id"]
    url = f"/api/procurement/{po_id}/action"
    assert secured.post(url, json={"action": "approve"}).status_code == 401
    assert secured.post(url, json={"action": "approve"}, headers={"X-API-Key": "wrong"}).status_code == 401
    assert secured.post(url, json={"action": "approve"}, headers={"X-API-Key": "s3cret-key"}).status_code == 200


def test_unexpected_errors_do_not_leak_internals(make_client, monkeypatch: pytest.MonkeyPatch) -> None:
    client = make_client()

    def boom() -> None:
        raise RuntimeError("database password is hunter2")

    monkeypatch.setattr(client.app.state.engine, "get_current_analysis", boom)
    safe_client = TestClient(client.app, raise_server_exceptions=False)
    res = safe_client.get("/api/analysis")
    assert res.status_code == 500
    assert res.json() == {"detail": "Internal server error"}
    assert "hunter2" not in res.text


def test_cloud_trace_is_correlated_in_logs(make_client, caplog: pytest.LogCaptureFixture) -> None:
    traced = make_client(google_cloud_project="demo-project")
    with caplog.at_level("INFO", logger="medsupply.http"):
        traced.get("/api/health", headers={"X-Cloud-Trace-Context": "abc123/1;o=1"})
    record = next(r for r in caplog.records if r.getMessage() == "request")
    assert record.__dict__["logging.googleapis.com/trace"] == "projects/demo-project/traces/abc123"
    assert record.__dict__["httpRequest"]["status"] == 200

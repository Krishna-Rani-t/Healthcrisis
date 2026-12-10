"""Optional approver authentication for decision endpoints."""

from __future__ import annotations

import hmac

from fastapi import Header, HTTPException, Request, status

from app.core.config import Settings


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

"""Runtime configuration loaded once from environment variables.

Every setting has a safe default so the app runs locally with zero setup,
while production (Cloud Run) overrides them through env vars / Secret Manager.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

_DEFAULT_ORIGINS = "http://localhost:5173,http://127.0.0.1:5173"
_DEFAULT_DIST = Path(__file__).resolve().parents[3] / "frontend" / "dist"


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int, minimum: int = 1) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return max(minimum, int(raw))
    except ValueError:
        return default


def _env_list(name: str, default: str) -> tuple[str, ...]:
    raw = os.getenv(name, default)
    return tuple(item.strip() for item in raw.split(",") if item.strip())


@dataclass(frozen=True)
class Settings:
    """Immutable application settings."""

    environment: str = "development"
    allowed_origins: tuple[str, ...] = field(default_factory=lambda: tuple(_DEFAULT_ORIGINS.split(",")))
    allowed_hosts: tuple[str, ...] = ("*",)
    enable_docs: bool = True
    max_body_bytes: int = 64 * 1024
    rate_limit_per_minute: int = 240
    copilot_rate_limit_per_minute: int = 20
    frontend_dist: Path = _DEFAULT_DIST
    approver_api_key: str | None = None
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-3.5-flash"
    gemini_timeout_ms: int = 12_000
    use_vertex_ai: bool = False
    google_cloud_project: str | None = None
    google_cloud_location: str = "us-central1"

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"

    @property
    def gemini_enabled(self) -> bool:
        """True when a Gemini backend (API key or Vertex AI project) is configured."""
        return bool(self.gemini_api_key) or (self.use_vertex_ai and bool(self.google_cloud_project))


def load_settings() -> Settings:
    """Build settings from the current process environment."""
    return Settings(
        environment=os.getenv("APP_ENV", "development"),
        allowed_origins=_env_list("ALLOWED_ORIGINS", _DEFAULT_ORIGINS),
        allowed_hosts=_env_list("ALLOWED_HOSTS", "*"),
        enable_docs=_env_bool("ENABLE_DOCS", True),
        max_body_bytes=_env_int("MAX_BODY_BYTES", 64 * 1024, minimum=1024),
        rate_limit_per_minute=_env_int("RATE_LIMIT_PER_MINUTE", 240),
        copilot_rate_limit_per_minute=_env_int("COPILOT_RATE_LIMIT_PER_MINUTE", 20),
        frontend_dist=Path(os.getenv("FRONTEND_DIST", str(_DEFAULT_DIST))),
        approver_api_key=os.getenv("APPROVER_API_KEY") or None,
        gemini_api_key=os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or None,
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash"),
        gemini_timeout_ms=_env_int("GEMINI_TIMEOUT_MS", 12_000, minimum=1000),
        use_vertex_ai=_env_bool("GOOGLE_GENAI_USE_VERTEXAI", False),
        google_cloud_project=os.getenv("GOOGLE_CLOUD_PROJECT") or None,
        google_cloud_location=os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1"),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide cached settings (call ``get_settings.cache_clear()`` in tests)."""
    return load_settings()

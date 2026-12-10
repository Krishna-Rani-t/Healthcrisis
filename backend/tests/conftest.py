"""Shared fixtures and factories for the test suite."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.engine.pipeline import SupplyIntelligenceEngine
from app.main import create_app


@pytest.fixture(autouse=True)
def _quiet_logs() -> None:
    logging.getLogger().setLevel(logging.WARNING)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """Isolated settings: no frontend build, generous rate limits, Gemini off."""
    return Settings(
        frontend_dist=tmp_path / "no-dist",
        rate_limit_per_minute=10_000,
        copilot_rate_limit_per_minute=10_000,
    )


@pytest.fixture
def make_client(settings: Settings) -> Iterator[Callable[..., TestClient]]:
    """Factory building a TestClient with optional settings overrides."""
    clients: list[TestClient] = []

    def _make(**overrides: Any) -> TestClient:
        client = TestClient(create_app(replace(settings, **overrides)))
        clients.append(client)
        return client

    yield _make
    for client in clients:
        client.close()


@pytest.fixture
def client(make_client: Callable[..., TestClient]) -> TestClient:
    return make_client()


@pytest.fixture
def engine() -> SupplyIntelligenceEngine:
    return SupplyIntelligenceEngine()

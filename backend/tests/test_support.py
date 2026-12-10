"""Configuration, structured logging and CSV export."""

from __future__ import annotations

import json
import logging
import sys

import pytest

from app.core.config import get_settings, load_settings
from app.core.logging import CloudJsonFormatter, configure_logging
from app.engine.pipeline import SupplyIntelligenceEngine
from app.services.export import build_plan_csv, safe_cell


def test_settings_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://a.example, https://b.example,")
    monkeypatch.setenv("ENABLE_DOCS", "false")
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "not-a-number")
    monkeypatch.setenv("MAX_BODY_BYTES", "10")
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    settings = load_settings()
    assert settings.is_production
    assert settings.allowed_origins == ("https://a.example", "https://b.example")
    assert settings.enable_docs is False
    assert settings.rate_limit_per_minute == 240
    assert settings.max_body_bytes == 1024  # clamped to a sane minimum
    assert settings.gemini_enabled


def test_settings_defaults_and_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("APP_ENV", "GEMINI_API_KEY", "GOOGLE_API_KEY", "RATE_LIMIT_PER_MINUTE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", " ")
    settings = load_settings()
    assert not settings.is_production
    assert not settings.gemini_enabled
    assert settings.rate_limit_per_minute == 240
    get_settings.cache_clear()
    assert get_settings() is get_settings()


def test_json_formatter_emits_cloud_logging_fields() -> None:
    record = logging.LogRecord("medsupply", logging.WARNING, __file__, 1, "hello %s", ("world",), None)
    record.request_id = "abc"
    payload = json.loads(CloudJsonFormatter().format(record))
    assert payload["severity"] == "WARNING"
    assert payload["message"] == "hello world"
    assert payload["request_id"] == "abc"


def test_json_formatter_includes_exceptions() -> None:
    try:
        raise ValueError("bad")
    except ValueError:
        record = logging.LogRecord("x", logging.ERROR, __file__, 1, "failed", (), sys.exc_info())
    assert "ValueError: bad" in json.loads(CloudJsonFormatter().format(record))["exception"]


def test_configure_logging_is_idempotent() -> None:
    configure_logging()
    configure_logging()
    root = logging.getLogger()
    assert sum(isinstance(h.formatter, CloudJsonFormatter) for h in root.handlers) == 1


@pytest.mark.parametrize("value", ["=HYPERLINK(1)", "+1", "-2", "@SUM(A1)", "\tx"])
def test_csv_cells_are_protected_from_formula_injection(value: str) -> None:
    assert safe_cell(value).startswith("'")


def test_plan_csv_excludes_rejected_items() -> None:
    engine = SupplyIntelligenceEngine()
    analysis = engine.get_current_analysis()
    rejected_t = analysis.transfer_proposals[0].id
    rejected_po = analysis.procurement_recommendations[0].id
    engine.apply_transfer_action(rejected_t, "reject")
    csv_text = build_plan_csv(engine.apply_procurement_action(rejected_po, "reject"))
    assert rejected_t not in csv_text
    assert rejected_po not in csv_text
    assert "purchase_order" in csv_text and "transfer" in csv_text

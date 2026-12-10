"""AI copilot: Gemini path (mocked), graceful fallback and rule-based answers."""

from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest

from app.core.config import Settings
from app.engine.pipeline import SupplyIntelligenceEngine
from app.models import NetworkAnalysisResponse, SimulationParams
from app.services.copilot import CopilotService
from app.services.prompting import MAX_CONTEXT_ITEMS, SYSTEM_INSTRUCTION, build_context, sanitize_question
from app.services.rule_engine import rules_answer


@pytest.fixture(scope="module")
def analysis() -> NetworkAnalysisResponse:
    return SupplyIntelligenceEngine().run_analysis(SimulationParams(preset_id="example_3x3"))


@pytest.fixture(scope="module")
def regional() -> NetworkAnalysisResponse:
    return SupplyIntelligenceEngine().get_current_analysis()


class FakeModels:
    def __init__(self, text: str | None = "Gemini says: transfer TRF-1.", error: Exception | None = None) -> None:
        self.text, self.error = text, error
        self.calls: list[dict[str, Any]] = []

    def generate_content(self, **kwargs: Any) -> SimpleNamespace:
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return SimpleNamespace(text=self.text)


def _service(models: FakeModels, **overrides: Any) -> CopilotService:
    settings = replace(Settings(gemini_api_key="test-key"), **overrides)
    return CopilotService(settings, client_factory=lambda: SimpleNamespace(models=models))


def test_sanitize_strips_control_characters() -> None:
    assert sanitize_question("  what\x00 is\n\tlow?\x7f ") == "what is low?"


def test_context_is_bounded_and_serialisable(regional: NetworkAnalysisResponse) -> None:
    context = build_context(regional)
    assert len(context["transfers"]) <= MAX_CONTEXT_ITEMS
    assert len(context["stockout_risks"]) <= MAX_CONTEXT_ITEMS
    assert len(json.dumps(context)) < 20_000


def test_gemini_answer_is_used_when_configured(analysis: NetworkAnalysisResponse) -> None:
    models = FakeModels()
    service = _service(models)
    assert service.backend == "gemini"
    res = service.answer("What should we transfer?", analysis)
    assert res.source == "gemini"
    assert res.model == "gemini-3.5-flash"
    assert res.answer.startswith("Gemini says")
    call = models.calls[0]
    assert call["config"].system_instruction == SYSTEM_INSTRUCTION
    assert call["config"].temperature == pytest.approx(0.2)
    assert "<question>What should we transfer?</question>" in call["contents"]
    service.answer("again", analysis)
    assert len(models.calls) == 2  # client is created once and reused


@pytest.mark.parametrize("models", [FakeModels(error=TimeoutError("slow")), FakeModels(text="  ")])
def test_gemini_failure_or_empty_reply_falls_back_to_rules(
    analysis: NetworkAnalysisResponse, models: FakeModels
) -> None:
    res = _service(models).answer("what expires soon?", analysis)
    assert res.source == "rules"
    assert res.answer.startswith("Expiry risks")


def test_rules_backend_when_gemini_not_configured(analysis: NetworkAnalysisResponse) -> None:
    service = CopilotService(Settings())
    assert service.backend == "rules"
    assert service.answer("summary please", analysis).source == "rules"


@pytest.mark.parametrize(
    ("question", "header"),
    [
        ("Which batches will expire and be wasted?", "Expiry risks"),
        ("What should we redistribute?", "Recommended redistribution"),
        ("What do we need to purchase?", "Procurement plan"),
        ("Where is a shortage coming?", "Predicted stockout risks"),
        ("Give me the big picture", "Network summary"),
    ],
)
def test_rules_intents(analysis: NetworkAnalysisResponse, question: str, header: str) -> None:
    assert rules_answer(question, analysis).answer.startswith(header)


def test_rules_filter_by_facility_and_medicine(analysis: NetworkAnalysisResponse) -> None:
    res = rules_answer("Why is Metro General short of ceftriaxone?", analysis)
    assert res.grounded_on == ["fac-a:med-x"]
    transfers = rules_answer("transfers for Facility C", analysis)
    assert transfers.grounded_on
    assert all(line.count("Facility C") for line in transfers.answer.splitlines()[1:])


def test_unknown_entities_fall_back_to_network_wide_answer(analysis: NetworkAnalysisResponse) -> None:
    res = rules_answer("Any shortage at the Lunar Base clinic of medicine Q?", analysis)
    assert len(res.grounded_on) > 1


def test_rules_report_when_nothing_matches(analysis: NetworkAnalysisResponse) -> None:
    empty = rules_answer("expiry at Facility A of Medicine X", analysis)
    assert "Nothing in the current analysis" in empty.answer


def test_default_client_is_built_from_api_key() -> None:
    service = CopilotService(Settings(gemini_api_key="fake-key-for-test"))
    client = service.client
    assert hasattr(client, "models")
    assert service.client is client


def test_vertex_ai_client_uses_project(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    class FakeClient:
        def __init__(self, **kwargs: Any) -> None:
            captured.update(kwargs)

    import google.genai

    monkeypatch.setattr(google.genai, "Client", FakeClient)
    settings = Settings(use_vertex_ai=True, google_cloud_project="proj", google_cloud_location="europe-west4")
    assert settings.gemini_enabled
    _ = CopilotService(settings).client
    assert captured["vertexai"] is True
    assert captured["project"] == "proj"
    assert captured["location"] == "europe-west4"

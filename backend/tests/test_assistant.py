"""Context-aware assistant: different personas get different, grounded decisions."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.engine.common import InvalidActionError, plural
from app.engine.pipeline import SupplyIntelligenceEngine
from app.models import AssistantContext, NetworkAnalysisResponse, SimulationParams
from app.services.assistant import MAX_ACTIONS, ResolvedContext, next_best_actions, resolve_context
from app.services.prompting import build_context
from app.services.rule_engine import rules_answer

PHARMACIST_A = ResolvedContext("facility_pharmacist", "fac-a", "Facility A (Metro General)")


@pytest.fixture
def engine() -> SupplyIntelligenceEngine:
    engine = SupplyIntelligenceEngine()
    engine.run_analysis(SimulationParams(preset_id="example_3x3"))
    return engine


@pytest.fixture
def analysis(engine: SupplyIntelligenceEngine) -> NetworkAnalysisResponse:
    return engine.get_current_analysis()


def _transfer_id(analysis: NetworkAnalysisResponse, frm: str, to: str, med: str) -> str:
    return next(
        p.id
        for p in analysis.transfer_proposals
        if (p.from_facility_id, p.to_facility_id, p.medicine_id) == (frm, to, med)
    )


class TestContextResolution:
    def test_defaults_to_network_coordinator(self, analysis: NetworkAnalysisResponse) -> None:
        ctx = resolve_context(None, analysis)
        assert ctx == ResolvedContext("network_coordinator")
        assert ctx.label == "network supply coordinator (whole network)"
        assert ctx.in_scope("anything")

    def test_facility_is_resolved_to_its_name(self, analysis: NetworkAnalysisResponse) -> None:
        ctx = resolve_context(AssistantContext(role="facility_pharmacist", facility_id="fac-a"), analysis)
        assert ctx.label == "facility pharmacist at Facility A (Metro General)"
        assert ctx.in_scope("fac-b", "fac-a") and not ctx.in_scope("fac-c")

    def test_unknown_facility_is_rejected(self, analysis: NetworkAnalysisResponse) -> None:
        with pytest.raises(InvalidActionError, match="central-hub"):
            resolve_context(AssistantContext(facility_id="central-hub"), analysis)


class TestPersonaDecisions:
    def test_pharmacist_sees_own_shortages_dispatches_and_fefo(self, analysis: NetworkAnalysisResponse) -> None:
        actions = next_best_actions(analysis, PHARMACIST_A)
        refs = [a.ref for a in actions]
        assert refs[0] == _transfer_id(analysis, "fac-b", "fac-a", "med-x")  # most urgent: 3.6 days left
        assert actions[0].text.startswith("Request approval for")
        assert any(a.text.startswith("Prepare dispatch") for a in actions)  # A donates insulin
        assert "BY-A01" in refs  # FEFO advice for A's own expiring batch
        shortages = [a.text for a in actions if "days of stock left at" in a.text]
        assert shortages and all(t.endswith("left at Facility A (Metro General).") for t in shortages)

    def test_pharmacist_confirms_receipt_once_approved(self, engine: SupplyIntelligenceEngine) -> None:
        tid = _transfer_id(engine.get_current_analysis(), "fac-b", "fac-a", "med-x")
        analysis = engine.apply_transfer_action(tid, "approve")
        first = next_best_actions(analysis, PHARMACIST_A)[0]
        assert first.ref == tid and first.text.startswith("Confirm receipt of")

    def test_pharmacist_escalates_purchase_when_no_transfer(self, engine: SupplyIntelligenceEngine) -> None:
        tid = _transfer_id(engine.get_current_analysis(), "fac-b", "fac-a", "med-x")
        analysis = engine.apply_transfer_action(tid, "reject")
        escalation = next(a for a in next_best_actions(analysis, PHARMACIST_A) if "Medicine X" in a.text)
        assert escalation.text.startswith("Escalate PO-")

    def test_pharmacist_rations_when_nothing_covers_the_gap(self, analysis: NetworkAnalysisResponse) -> None:
        bare = analysis.model_copy(update={"transfer_proposals": [], "procurement_recommendations": []})
        texts = [a.text for a in next_best_actions(bare, PHARMACIST_A)]
        assert texts[0].startswith("Ration and monitor Medicine X")

    def test_coordinator_approves_highest_priority_transfers(self, analysis: NetworkAnalysisResponse) -> None:
        actions = next_best_actions(analysis, ResolvedContext("network_coordinator"))
        pending = sorted(analysis.transfer_proposals, key=lambda p: p.priority_score, reverse=True)
        assert [a.ref for a in actions] == [p.id for p in pending[:MAX_ACTIONS]]
        assert all(a.text.startswith("Approve TRF-") for a in actions)

    def test_coordinator_escalates_uncovered_shortages(self, engine: SupplyIntelligenceEngine) -> None:
        for p in engine.get_current_analysis().transfer_proposals:
            engine.apply_transfer_action(p.id, "reject")
        actions = next_best_actions(engine.get_current_analysis(), ResolvedContext("network_coordinator"))
        assert actions and all(a.text.startswith("Escalate") for a in actions)
        assert "fast-track PO-" in actions[0].text

    def test_coordinator_without_po_suggests_emergency_supplier(self, analysis: NetworkAnalysisResponse) -> None:
        bare = analysis.model_copy(update={"transfer_proposals": [], "procurement_recommendations": []})
        actions = next_best_actions(bare, ResolvedContext("network_coordinator"))
        assert "find an emergency supplier" in actions[0].text

    def test_procurement_officer_orders_by_urgency_and_holds_covered_items(
        self, analysis: NetworkAnalysisResponse
    ) -> None:
        actions = next_best_actions(analysis, ResolvedContext("procurement_officer"), limit=20)
        texts = [a.text for a in actions]
        assert texts[0].split(":")[0] in {"Emergency", "Scheduled", "Monitor"}
        assert any(t.startswith("Hold purchasing") for t in texts)
        assert texts[-1].startswith("Budget check")

    def test_actions_are_limited_and_deterministic(self, analysis: NetworkAnalysisResponse) -> None:
        ctx = ResolvedContext("network_coordinator")
        assert len(next_best_actions(analysis, ctx)) <= MAX_ACTIONS
        assert next_best_actions(analysis, ctx) == next_best_actions(analysis, ctx)


class TestContextAwareAnswers:
    def test_open_question_returns_personal_next_actions(self, analysis: NetworkAnalysisResponse) -> None:
        res = rules_answer("What should I do next?", analysis, PHARMACIST_A)
        assert res.answer.startswith("Next best actions for the facility pharmacist at Facility A")
        assert res.context_label == PHARMACIST_A.label
        assert res.grounded_on[0].startswith("TRF-")

    def test_question_without_topic_defaults_to_next_actions(self, analysis: NetworkAnalysisResponse) -> None:
        assert rules_answer("hello there", analysis).answer.startswith("Next best actions")

    def test_named_facility_in_question_overrides_context(self, analysis: NetworkAnalysisResponse) -> None:
        res = rules_answer("What should Facility C do next?", analysis, PHARMACIST_A)
        assert "Facility C (South Clinic):" in res.answer.splitlines()[0]

    def test_context_facility_scopes_topic_answers(self, analysis: NetworkAnalysisResponse) -> None:
        res = rules_answer("Which batches expire?", analysis, PHARMACIST_A)
        assert res.grounded_on == ["BY-A01"]

    def test_balanced_scope_says_nothing_urgent(self, analysis: NetworkAnalysisResponse) -> None:
        calm = analysis.model_copy(
            update={"forecasts": [], "transfer_proposals": [], "procurement_recommendations": [], "expiry_risks": []}
        )
        assert "Nothing urgent" in rules_answer("what next?", calm, PHARMACIST_A).answer

    def test_llm_prompt_context_includes_persona_and_ranked_actions(self, analysis: NetworkAnalysisResponse) -> None:
        context = build_context(analysis, PHARMACIST_A)
        assert context["user_context"]["facility"] == "Facility A (Metro General)"
        assert context["recommended_next_actions"][0].startswith("Request approval for")


def test_copilot_endpoint_uses_context(client: TestClient) -> None:
    client.post("/api/reset?preset_id=example_3x3")
    payload = {"question": "What should I do next?", "context": {"role": "procurement_officer"}}
    body = client.post("/api/copilot", json=payload).json()
    assert body["context_label"] == "procurement officer (whole network)"
    assert body["grounded_on"][0].startswith("PO-")


@pytest.mark.parametrize(
    ("context", "status"),
    [
        ({"role": "hacker"}, 422),
        ({"facility_id": "../etc"}, 422),
        ({"facility_id": "ghost-clinic"}, 400),
        ({"role": "facility_pharmacist", "facility_id": "fac-a", "extra": 1}, 422),
    ],
)
def test_copilot_context_is_validated(client: TestClient, context: dict[str, object], status: int) -> None:
    client.post("/api/reset?preset_id=example_3x3")
    assert client.post("/api/copilot", json={"question": "next?", "context": context}).status_code == status


def test_plural_helper() -> None:
    assert plural(1, "unit") == "1 unit"
    assert plural(0, "unit") == "0 units"

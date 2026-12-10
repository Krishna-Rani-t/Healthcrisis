"""End-to-end engine behaviour, human-in-the-loop actions and the problem-statement scenario."""

from __future__ import annotations

import threading
from typing import Any

import pytest

from app.engine.common import ACTION_LOG_LIMIT, InvalidActionError, UnknownEntityError
from app.engine.pipeline import SupplyIntelligenceEngine, _with_quantity
from app.models import SimulationParams, TransferProposal


def _b_to_a_medicine_x(engine: SupplyIntelligenceEngine) -> TransferProposal:
    res = engine.run_analysis(SimulationParams(preset_id="example_3x3"))
    return next(
        t
        for t in res.transfer_proposals
        if (t.from_facility_id, t.to_facility_id, t.medicine_id) == ("fac-b", "fac-a", "med-x")
    )


class TestProblemStatementScenario:
    """Facility A/B/C x Medicine X/Y/Z from section 4 of the challenge."""

    def test_inventory_table_is_reproduced_exactly(self, engine: SupplyIntelligenceEngine) -> None:
        res = engine.run_analysis(SimulationParams(preset_id="example_3x3"))
        stock = {(f.facility_id, f.medicine_id): f.on_hand_units for f in res.forecasts}
        assert stock == {
            ("fac-a", "med-x"): 5, ("fac-b", "med-x"): 100, ("fac-c", "med-x"): 20,
            ("fac-a", "med-y"): 80, ("fac-b", "med-y"): 10, ("fac-c", "med-y"): 15,
            ("fac-a", "med-z"): 20, ("fac-b", "med-z"): 15, ("fac-c", "med-z"): 120,
        }  # fmt: skip

    def test_facility_a_runs_out_of_medicine_x_in_about_four_days(self, engine: SupplyIntelligenceEngine) -> None:
        res = engine.run_analysis(SimulationParams(preset_id="example_3x3"))
        fc = next(f for f in res.forecasts if (f.facility_id, f.medicine_id) == ("fac-a", "med-x"))
        assert fc.risk_level == "critical"
        assert 3.0 <= fc.days_of_stock <= 4.5

    def test_facility_b_has_sufficient_stock_some_of_which_will_expire(self, engine: SupplyIntelligenceEngine) -> None:
        res = engine.run_analysis(SimulationParams(preset_id="example_3x3"))
        fc_b = next(f for f in res.forecasts if (f.facility_id, f.medicine_id) == ("fac-b", "med-x"))
        assert fc_b.risk_level == "surplus"
        expiring = [e for e in res.expiry_risks if (e.facility_id, e.medicine_id) == ("fac-b", "med-x")]
        assert expiring and expiring[0].unconsumable_surplus_units > 0

    def test_transfer_b_to_a_is_proposed_and_rescues_expiring_units(self, engine: SupplyIntelligenceEngine) -> None:
        transfer = _b_to_a_medicine_x(engine)
        assert transfer.expiry_units_rescued > 0
        assert transfer.constraints.arrives_before_stockout
        assert transfer.recipient_days_of_stock_after > transfer.recipient_days_of_stock_before
        assert transfer.status == "pending"  # proposal only; humans authorise


class TestHumanActions:
    def test_approval_survives_scenario_changes_thanks_to_stable_ids(self, engine: SupplyIntelligenceEngine) -> None:
        transfer = _b_to_a_medicine_x(engine)
        engine.apply_transfer_action(transfer.id, "approve")
        rerun = engine.run_analysis(SimulationParams(preset_id="example_3x3", demand_surge_multiplier=1.2))
        same = next(t for t in rerun.transfer_proposals if t.id == transfer.id)
        assert same.status == "approved"
        assert (same.from_facility_id, same.to_facility_id, same.medicine_id) == ("fac-b", "fac-a", "med-x")

    def test_reject_then_approve_or_execute_is_refused(self, engine: SupplyIntelligenceEngine) -> None:
        transfer = _b_to_a_medicine_x(engine)
        res = engine.apply_transfer_action(transfer.id, "reject")
        assert next(t for t in res.transfer_proposals if t.id == transfer.id).status == "rejected"
        for action in ("approve", "execute"):
            with pytest.raises(InvalidActionError):
                engine.apply_transfer_action(transfer.id, action)
        with pytest.raises(InvalidActionError):
            engine.apply_transfer_action(transfer.id, "update_qty", 3)

    @pytest.mark.parametrize("bad_qty", [None, 0, 10_000])
    def test_quantity_edit_is_bounded_by_max_quantity(
        self, engine: SupplyIntelligenceEngine, bad_qty: int | None
    ) -> None:
        transfer = _b_to_a_medicine_x(engine)
        with pytest.raises(InvalidActionError):
            engine.apply_transfer_action(transfer.id, "update_qty", bad_qty)

    def test_quantity_edit_rescales_impact(self, engine: SupplyIntelligenceEngine) -> None:
        transfer = _b_to_a_medicine_x(engine)
        new_qty = transfer.max_quantity
        res = engine.apply_transfer_action(transfer.id, "update_qty", new_qty)
        edited = next(t for t in res.transfer_proposals if t.id == transfer.id)
        assert edited.quantity == new_qty
        assert edited.recipient_days_of_stock_after > transfer.recipient_days_of_stock_after
        assert any("quantity" in line for line in res.transfer_action_log)

    def test_execute_moves_units_between_facilities(self, engine: SupplyIntelligenceEngine) -> None:
        transfer = _b_to_a_medicine_x(engine)
        res = engine.apply_transfer_action(transfer.id, "execute")
        stock = {(f.facility_id, f.medicine_id): f for f in res.forecasts}
        assert stock[("fac-a", "med-x")].on_hand_units == 5 + transfer.quantity
        assert stock[("fac-b", "med-x")].on_hand_units == 100 - transfer.quantity
        assert stock[("fac-a", "med-x")].days_of_stock > 4.5
        received = [b for b in res.batches if b.batch_id == f"{transfer.batch_id}@fac-a"]
        assert received and received[0].quantity == transfer.quantity
        assert res.transfer_action_log[0].endswith(
            f"moved {transfer.quantity} x {transfer.medicine_name} from {transfer.from_facility_name} "
            f"to {transfer.to_facility_name}."
        )

    def test_execute_fails_if_batch_stock_changed(self, engine: SupplyIntelligenceEngine) -> None:
        transfer = _b_to_a_medicine_x(engine)
        source = next(b for b in engine._batches if b.batch_id == transfer.batch_id)
        source.quantity = 0
        with pytest.raises(InvalidActionError):
            engine.apply_transfer_action(transfer.id, "execute")

    def test_executing_twice_merges_into_received_batch(self, engine: SupplyIntelligenceEngine) -> None:
        transfer = _b_to_a_medicine_x(engine)
        engine.apply_transfer_action(transfer.id, "execute")
        engine._execute_transfer(transfer.model_copy(update={"quantity": 2}))
        received = [b for b in engine._batches if b.batch_id == f"{transfer.batch_id}@fac-a"]
        assert len(received) == 1
        assert received[0].quantity == transfer.quantity + 2

    def test_unknown_ids_raise(self, engine: SupplyIntelligenceEngine) -> None:
        with pytest.raises(UnknownEntityError, match="TRF-00000000"):
            engine.apply_transfer_action("TRF-00000000", "approve")
        with pytest.raises(UnknownEntityError):
            engine.apply_procurement_action("PO-00000000", "approve")

    def test_procurement_approval_and_rejection(self, engine: SupplyIntelligenceEngine) -> None:
        res = engine.run_analysis(SimulationParams(preset_id="regional_network"))
        first, second = res.procurement_recommendations[:2]
        engine.apply_procurement_action(first.id, "approve")
        res = engine.apply_procurement_action(second.id, "reject")
        status = {po.id: po.status for po in res.procurement_recommendations}
        assert status[first.id] == "approved"
        assert status[second.id] == "rejected"
        assert res.kpis.recommended_procurement_cost < sum(p.estimated_cost for p in res.procurement_recommendations)

    def test_action_log_is_bounded(self, engine: SupplyIntelligenceEngine) -> None:
        transfer = _b_to_a_medicine_x(engine)
        for _ in range(ACTION_LOG_LIMIT + 20):
            res = engine.apply_transfer_action(transfer.id, "approve")
        assert len(res.transfer_action_log) == ACTION_LOG_LIMIT


class TestScenarioControl:
    def test_reset_restores_inventory_and_clears_decisions(self, engine: SupplyIntelligenceEngine) -> None:
        transfer = _b_to_a_medicine_x(engine)
        engine.apply_transfer_action(transfer.id, "execute")
        res = engine.reset()
        assert res.preset_id == "example_3x3"
        assert res.transfer_action_log == []
        stock = {(f.facility_id, f.medicine_id): f.on_hand_units for f in res.forecasts}
        assert stock[("fac-a", "med-x")] == 5

    def test_switching_preset_and_unknown_preset(self, engine: SupplyIntelligenceEngine) -> None:
        assert engine.reset("example_3x3").preset_id == "example_3x3"
        assert {p.id for p in engine.list_presets()} == {"regional_network", "example_3x3"}
        with pytest.raises(UnknownEntityError):
            engine.reset("nope")
        with pytest.raises(UnknownEntityError):
            engine.run_analysis(SimulationParams(preset_id="nope"))

    @pytest.mark.parametrize(
        "params",
        [
            {"surge_facility_id": "ghost"},
            {"surge_medicine_id": "ghost"},
            {"disrupted_routes": ["central-hub->ghost"]},
        ],
    )
    def test_params_must_reference_known_entities(
        self, engine: SupplyIntelligenceEngine, params: dict[str, Any]
    ) -> None:
        with pytest.raises(InvalidActionError):
            engine.run_analysis(SimulationParams(**params))

    def test_stress_scenario_increases_risk(self, engine: SupplyIntelligenceEngine) -> None:
        base = engine.run_analysis(SimulationParams())
        stressed = engine.run_analysis(SimulationParams(demand_surge_multiplier=2.0, lead_time_delay_days=7))
        assert stressed.kpis.critical_stockout_risks >= base.kpis.critical_stockout_risks
        assert stressed.kpis.network_resilience_score <= base.kpis.network_resilience_score

    def test_regional_network_is_internally_consistent(self, engine: SupplyIntelligenceEngine) -> None:
        res = engine.get_current_analysis()
        assert res.preset_id == "regional_network"
        assert len({t.id for t in res.transfer_proposals}) == len(res.transfer_proposals)
        assert len({p.id for p in res.procurement_recommendations}) == len(res.procurement_recommendations)
        assert all(t.constraints.donor_buffer_ok for t in res.transfer_proposals)
        assert all(t.quantity <= t.max_quantity for t in res.transfer_proposals)
        assert res.executive_brief
        statuses = {f.overall_status for f in res.facilities}
        assert statuses <= {"critical", "warning", "healthy"}
        # Cold-chain medicines are never planned for the non-cold-chain clinic.
        assert not any(f.facility_id == "east-clinic" and f.medicine_id == "insulin" for f in res.forecasts)

    def test_balanced_network_reports_no_alerts(self) -> None:
        from app.data_presets import build_example_3x3_preset
        from app.engine.pipeline import build_executive_brief, compute_kpis

        preset = build_example_3x3_preset()
        kpis = compute_kpis([], [], [], [])
        assert build_executive_brief(preset, kpis, [], [], [], []) == [
            f"{preset.name} is balanced: no critical stockout or wastage alerts."
        ]


def test_with_quantity_is_noop_for_same_quantity(engine: SupplyIntelligenceEngine) -> None:
    transfer = _b_to_a_medicine_x(engine)
    assert _with_quantity(transfer, transfer.quantity) is transfer


def test_engine_is_thread_safe_under_concurrent_requests(engine: SupplyIntelligenceEngine) -> None:
    errors: list[BaseException] = []

    def worker(multiplier: float) -> None:
        try:
            for _ in range(5):
                engine.run_analysis(SimulationParams(demand_surge_multiplier=multiplier))
                engine.get_current_analysis()
        except BaseException as exc:  # pragma: no cover - only on failure
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(1.0 + i / 10,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []

"""Smart redistribution: every feasibility constraint is enforced."""

from __future__ import annotations

from app.engine.expiry import analyze_batch_expiry
from app.engine.forecasting import build_stock_forecasts
from app.engine.redistribution import RouteIndex, generate_redistribution_proposals
from app.models import Batch, ConsumptionHistory, Facility, Medicine, Route, SimulationParams, TransferProposal
from tests.factories import make_facility, make_medicine


def _route(cold: bool = True, transit: float = 0.5) -> list[Route]:
    return [
        Route(from_facility_id="d1", to_facility_id="r1", distance_km=30, transit_days=transit, cold_chain_capable=cold)
    ]


def _plan(
    *,
    med: Medicine | None = None,
    donor_qty: int = 100,
    donor_expiry: int = 30,
    recipient_qty: int = 4,
    routes: list[Route] | None = None,
    params: SimulationParams | None = None,
    facilities: list[Facility] | None = None,
) -> list[TransferProposal]:
    med = med or make_medicine("med", criticality="critical")
    facs = facilities or [make_facility("d1", kind="Cold-Chain Hub"), make_facility("r1", lead=7, kind="Rural Clinic")]
    params = params or SimulationParams()
    batches = [
        Batch(batch_id="B-D", facility_id="d1", medicine_id=med.id, quantity=donor_qty, days_until_expiry=donor_expiry),
        Batch(batch_id="B-R", facility_id="r1", medicine_id=med.id, quantity=recipient_qty, days_until_expiry=30),
    ]
    histories = [ConsumptionHistory(facility_id=f.id, medicine_id=med.id, daily_usage=[2.0] * 14) for f in facs]
    forecasts = build_stock_forecasts(facs, [med], batches, histories, params)
    _, unconsumable = analyze_batch_expiry(facs, [med], batches, forecasts, params)
    return generate_redistribution_proposals(
        facs, [med], batches, routes if routes is not None else _route(), forecasts, unconsumable, params
    )


def test_feasible_transfer_is_proposed_with_all_constraints_satisfied() -> None:
    (proposal,) = _plan()
    assert proposal.from_facility_id == "d1"
    assert proposal.to_facility_id == "r1"
    assert proposal.recipient_days_of_stock_after > proposal.recipient_days_of_stock_before
    assert proposal.quantity <= proposal.max_quantity
    checks = proposal.constraints
    assert all(
        [
            checks.cold_chain_ok,
            checks.donor_buffer_ok,
            checks.arrives_before_stockout,
            checks.post_transit_shelf_life_ok,
            checks.route_available,
        ]
    )
    assert proposal.id.startswith("TRF-")
    assert "Approve dispatch" in proposal.explanation.recommended_action


def test_cold_chain_medicine_needs_cold_route() -> None:
    insulin = make_medicine("insulin", cold=True, criticality="critical")
    assert _plan(med=insulin, routes=_route(cold=False)) == []
    (allowed,) = _plan(med=insulin, routes=_route(cold=True))
    assert any("Refrigerated" in note for note in allowed.constraints.notes)


def test_cold_chain_medicine_needs_cold_storage_at_both_ends() -> None:
    insulin = make_medicine("insulin", cold=True)
    facs = [make_facility("d1", cold=False), make_facility("r1", lead=7)]
    assert _plan(med=insulin, facilities=facs) == []


def test_disrupted_route_blocks_transfer_in_both_directions() -> None:
    assert _plan(params=SimulationParams(disrupted_routes=["r1->d1"])) == []


def test_missing_route_blocks_transfer() -> None:
    assert _plan(routes=[]) == []


def test_transit_slower_than_stockout_is_rejected() -> None:
    assert _plan(routes=_route(transit=4.0)) == []


def test_batch_without_usable_shelf_life_after_transit_is_skipped() -> None:
    assert _plan(donor_expiry=5, routes=_route(transit=0.5)) == []


def test_donor_keeps_its_own_lead_time_and_safety_cover() -> None:
    # Donor: 2/day * (5d lead + 5d safety) = 20 units floor; only 4 spare -> sends at most 4.
    proposals = _plan(donor_qty=24, donor_expiry=60)
    assert sum(p.quantity for p in proposals) <= 4


def test_doomed_stock_can_be_sent_even_below_donor_floor() -> None:
    # 40 units expiring in 12 days at 2/day -> 16 will expire unused, so they may leave the donor.
    (proposal,) = _plan(donor_qty=40, donor_expiry=12)
    assert proposal.expiry_units_rescued > 0
    assert proposal.constraints.donor_buffer_ok


def test_ids_are_stable_across_runs() -> None:
    assert [p.id for p in _plan()] == [p.id for p in _plan()]


def test_route_index_is_undirected_and_honours_disruptions() -> None:
    routes = [Route(from_facility_id="a", to_facility_id="b", distance_km=1, transit_days=0.1)]
    index = RouteIndex(routes, disrupted=[])
    assert index.usable("b", "a") is routes[0]
    assert RouteIndex(routes, disrupted=["b->a"]).usable("a", "b") is None
    assert index.usable("a", "c") is None

"""Net-aware procurement planning."""

from __future__ import annotations

import pytest

from app.engine.procurement import generate_procurement_recommendations, round_to_pack
from app.models import ExpiryRiskItem, SimulationParams, TransferProposal
from tests.factories import make_facility, make_forecast, make_medicine


def _transfer(status: str = "pending", qty: int = 30, to: str = "f1", frm: str = "f2") -> TransferProposal:
    from app.models import DecisionExplanation, TransferConstraintCheck

    return TransferProposal(
        id="TRF-00000001",
        from_facility_id=frm,
        from_facility_name=frm,
        to_facility_id=to,
        to_facility_name=to,
        medicine_id="m1",
        medicine_name="M1",
        batch_id="B",
        quantity=qty,
        max_quantity=qty,
        distance_km=1,
        transit_days=0.5,
        donor_days_of_stock_before=1,
        donor_days_of_stock_after=1,
        recipient_days_of_stock_before=1,
        recipient_days_of_stock_after=2,
        expiry_units_rescued=0,
        stockout_days_prevented=1,
        priority_score=1,
        status=status,
        constraints=TransferConstraintCheck(
            cold_chain_ok=True,
            donor_buffer_ok=True,
            arrives_before_stockout=True,
            post_transit_shelf_life_ok=True,
            route_available=True,
            notes=[],
        ),
        explanation=DecisionExplanation(
            headline="h",
            why_summary="w",
            causal_factors=[],
            recommended_action="a",
            expected_impact="i",
            confidence_score=0.9,
        ),
    )


def _plan(on_hand: int, transfers: list[TransferProposal] | None = None, expiring: int = 0):
    forecast = make_forecast(on_hand=on_hand, demand=2.0, lead_time_days=5, reorder_point_units=20)
    risks = []
    if expiring:
        risks.append(
            ExpiryRiskItem(
                batch_id="B",
                facility_id="f1",
                facility_name="F1",
                medicine_id="m1",
                medicine_name="M1",
                quantity=expiring,
                days_until_expiry=5,
                projected_local_consumption_before_expiry=0,
                unconsumable_surplus_units=expiring,
                waste_value_at_risk=0,
                severity="immediate",
                recommended_action="x",
            )
        )
    return generate_procurement_recommendations(
        [make_facility("f1"), make_facility("f2")],
        [make_medicine("m1", unit_cost=2.0)],
        [forecast],
        risks,
        transfers or [],
        SimulationParams(),
    )


@pytest.mark.parametrize(("raw", "expected"), [(1, 10), (11, 15), (15, 15), (42, 45)])
def test_orders_round_up_to_pack_size_with_minimum(raw: int, expected: int) -> None:
    assert round_to_pack(raw) == expected


def test_no_order_when_position_is_above_reorder_point() -> None:
    assert _plan(on_hand=40) == []


def test_emergency_order_when_cover_is_below_lead_time() -> None:
    (po,) = _plan(on_hand=4)
    assert po.urgency == "emergency"
    assert po.order_by_day == 0
    # target = 2/day * (5 lead + 5 safety + 7 review) = 34 -> 34 - 4 = 30
    assert po.recommended_order_qty == 30
    assert po.estimated_cost == 60.0
    assert po.id.startswith("PO-")


def test_scheduled_order_when_inside_safety_buffer() -> None:
    (po,) = _plan(on_hand=14)
    assert po.urgency == "scheduled"


def test_inbound_transfer_reduces_or_removes_purchase() -> None:
    assert _plan(on_hand=4, transfers=[_transfer(qty=30)]) == []
    (po,) = _plan(on_hand=4, transfers=[_transfer(status="rejected", qty=30)])
    assert po.inbound_transfer_units == 0


def test_unusable_expiring_stock_increases_purchase() -> None:
    (po,) = _plan(on_hand=24, expiring=12)
    assert po.expiring_unusable_units == 12
    assert "expiring unused -12" in po.explanation.causal_factors[0]

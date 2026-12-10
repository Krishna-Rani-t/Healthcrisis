"""Medicine expiry intelligence: FEFO simulation and severity ranking."""

from __future__ import annotations

import pytest

from app.engine.expiry import analyze_batch_expiry, simulate_fefo
from app.models import Batch, SimulationParams
from tests.factories import make_facility, make_forecast, make_medicine


def _batch(bid: str, qty: int, days: int) -> Batch:
    return Batch(batch_id=bid, facility_id="f1", medicine_id="m1", quantity=qty, days_until_expiry=days)


def test_fefo_depletion_is_cumulative_across_batches() -> None:
    # 2 units/day: B1 (30u, 10d) uses 20 and wastes 10; B2 (20u, 15d) starts on day 10 -> uses 10, wastes 10.
    result = simulate_fefo([_batch("B2", 20, 15), _batch("B1", 30, 10)], daily_demand=2.0)
    assert result["B1"] == (20.0, 10)
    assert result["B2"] == (10.0, 10)


def test_zero_demand_or_expired_batch_is_fully_unconsumable() -> None:
    assert simulate_fefo([_batch("B", 12, 10)], daily_demand=0.0)["B"] == (0.0, 12)
    assert simulate_fefo([_batch("X", 7, 0)], daily_demand=5.0)["X"] == (0.0, 7)


def _analyze(batches: list[Batch], demand: float, threshold: int = 30):
    return analyze_batch_expiry(
        [make_facility("f1")],
        [make_medicine("m1", unit_cost=10.0)],
        batches,
        [make_forecast(demand=demand)],
        SimulationParams(expiry_threshold_days=threshold),
    )


def test_items_carry_waste_value_and_actionable_advice() -> None:
    items, unconsumable = _analyze([_batch("B1", 30, 10), _batch("B2", 20, 15)], demand=2.0)
    assert unconsumable == {"B1": 10, "B2": 10}
    by_id = {i.batch_id: i for i in items}
    assert by_id["B1"].waste_value_at_risk == 100.0
    assert by_id["B1"].severity == "immediate"
    assert by_id["B2"].severity == "warning"
    assert "Redistribute 10" in by_id["B1"].recommended_action


@pytest.mark.parametrize(
    ("qty", "days", "demand", "expected"),
    [
        (10, 20, 2.0, "watch"),  # fully consumable but inside the window
        (100, 45, 1.0, "watch"),  # surplus just outside the window (<= 2x threshold)
        (100, 70, 1.0, None),  # surplus far beyond the window is not flagged yet
        (10, 80, 2.0, None),  # long-dated and fully consumable
    ],
)
def test_severity_bands(qty: int, days: int, demand: float, expected: str | None) -> None:
    items, _ = _analyze([_batch("B", qty, days)], demand=demand)
    assert (items[0].severity if items else None) == expected


def test_watchlist_is_sorted_by_severity_then_size() -> None:
    items, _ = _analyze([_batch("SAFE", 5, 25), _batch("BIG", 90, 8), _batch("MID", 60, 20)], demand=1.0)
    assert items[0].batch_id == "BIG"
    assert items[-1].severity == "watch"
    assert "front of the FEFO queue" in items[-1].recommended_action


def test_missing_forecast_treats_demand_as_zero() -> None:
    items, unconsumable = analyze_batch_expiry(
        [make_facility("f1")], [make_medicine("m1")], [_batch("B", 5, 12)], [], SimulationParams()
    )
    assert unconsumable["B"] == 5
    assert items[0].severity == "warning"

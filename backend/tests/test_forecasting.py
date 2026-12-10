"""Predictive stockout intelligence: demand model, risk bands and explanations."""

from __future__ import annotations

from itertools import pairwise

import pytest

from app.engine.common import MIN_DAILY_DEMAND, stable_id
from app.engine.explanations import confidence_from_accuracy
from app.engine.forecasting import (
    build_stock_forecasts,
    classify_risk,
    compute_demand_metrics,
    fit_holt_damped,
)
from app.models import Batch, ConsumptionHistory, SimulationParams
from tests.factories import make_facility, make_medicine


class TestHoltModel:
    def test_flat_series_forecasts_its_level_with_zero_error(self) -> None:
        fit = fit_holt_damped([4.0] * 14)
        assert fit.forecast(7) == pytest.approx([4.0] * 7)
        assert fit.mape_pct == 0.0
        assert fit.rmse == 0.0

    def test_rising_series_projects_above_its_mean(self) -> None:
        series = [float(v) for v in range(1, 15)]
        fit = fit_holt_damped(series)
        assert fit.trend > 0
        assert fit.forecast(1)[0] > sum(series) / len(series)

    def test_damped_trend_flattens_over_horizon(self) -> None:
        fit = fit_holt_damped([float(v) for v in range(1, 15)])
        path = fit.forecast(30)
        increments = [b - a for a, b in pairwise(path)]
        assert increments[-1] < increments[0]

    def test_forecast_never_negative_for_collapsing_demand(self) -> None:
        fit = fit_holt_damped([10.0, 8.0, 6.0, 4.0, 2.0, 1.0, 0.5, 0.2])
        assert min(fit.forecast(30)) >= 0.0

    @pytest.mark.parametrize("series", [[], [3.0], [2.0, 4.0]])
    def test_short_series_fall_back_to_mean(self, series: list[float]) -> None:
        fit = fit_holt_damped(series)
        assert fit.trend == 0.0
        expected = sum(series) / len(series) if series else 0.0
        assert fit.level == pytest.approx(expected)


class TestDemandMetrics:
    def test_empty_history_uses_minimum_demand(self) -> None:
        model = compute_demand_metrics([])
        assert model.forecast_daily == MIN_DAILY_DEMAND
        assert model.surge_detected is False

    def test_scenario_multiplier_scales_forecast_and_flags_surge(self) -> None:
        base = compute_demand_metrics([5.0] * 14)
        surged = compute_demand_metrics([5.0] * 14, surge_multiplier=2.0)
        assert surged.forecast_daily == pytest.approx(base.forecast_daily * 2.0, rel=0.01)
        assert surged.surge_detected and not base.surge_detected

    def test_organic_trend_is_detected_as_surge(self) -> None:
        model = compute_demand_metrics([2.0] * 9 + [3.0, 3.2, 3.4, 3.6, 3.8])
        assert model.trend_pct >= 18.0
        assert model.surge_detected

    def test_zero_history_has_no_trend(self) -> None:
        model = compute_demand_metrics([0.0] * 14)
        assert model.trend_pct == 0.0
        assert model.forecast_daily == MIN_DAILY_DEMAND


@pytest.mark.parametrize(
    ("days", "on_hand", "expected"),
    [
        (0.0, 0, "critical"),
        (3.0, 6, "critical"),
        (6.0, 12, "high"),
        (9.0, 18, "moderate"),
        (15.0, 30, "healthy"),
        (40.0, 80, "surplus"),
    ],
)
def test_classify_risk_bands(days: float, on_hand: int, expected: str) -> None:
    assert classify_risk(days, lead_time_days=7, safety_days=5, on_hand_units=on_hand, planning_horizon_days=21) == (
        expected
    )


@pytest.mark.parametrize(("mape", "expected"), [(0.0, 0.95), (10.0, 0.85), (95.0, 0.66)])
def test_confidence_is_discounted_by_backtest_error(mape: float, expected: float) -> None:
    assert confidence_from_accuracy(0.95, mape) == pytest.approx(expected, abs=0.01)


def test_confidence_is_bounded() -> None:
    assert 0.5 <= confidence_from_accuracy(0.4, 50) <= 0.98
    assert confidence_from_accuracy(1.2, 0) == 0.98


class TestBuildStockForecasts:
    def test_skips_cold_chain_medicine_at_non_cold_facility(self) -> None:
        facs = [make_facility("hot", cold=False), make_facility("cold")]
        med = make_medicine("insulin", cold=True)
        histories = [ConsumptionHistory(facility_id=f.id, medicine_id="insulin", daily_usage=[1.0] * 14) for f in facs]
        forecasts = build_stock_forecasts(facs, [med], [], histories, SimulationParams())
        assert [f.facility_id for f in forecasts] == ["cold"]

    def test_unstocked_pairs_are_ignored_and_stock_without_history_uses_default(self) -> None:
        fac = make_facility("f1")
        meds = [make_medicine("a"), make_medicine("b")]
        batches = [Batch(batch_id="B", facility_id="f1", medicine_id="a", quantity=10, days_until_expiry=20)]
        forecasts = build_stock_forecasts([fac], meds, batches, [], SimulationParams())
        assert [(f.medicine_id, f.on_hand_units) for f in forecasts] == [("a", 10)]
        assert forecasts[0].forecast_daily_demand == pytest.approx(1.0)

    def test_expired_batches_do_not_count_as_stock(self) -> None:
        fac, med = make_facility("f1"), make_medicine("m1")
        batches = [
            Batch(batch_id="OLD", facility_id="f1", medicine_id="m1", quantity=50, days_until_expiry=0),
            Batch(batch_id="NEW", facility_id="f1", medicine_id="m1", quantity=8, days_until_expiry=30),
        ]
        history = [ConsumptionHistory(facility_id="f1", medicine_id="m1", daily_usage=[2.0] * 14)]
        (forecast,) = build_stock_forecasts([fac], [med], batches, history, SimulationParams())
        assert forecast.on_hand_units == 8

    def test_targeted_surge_only_hits_selected_pair(self) -> None:
        facs = [make_facility("f1"), make_facility("f2")]
        med = make_medicine("m1")
        histories = [ConsumptionHistory(facility_id=f.id, medicine_id="m1", daily_usage=[2.0] * 14) for f in facs]
        params = SimulationParams(demand_surge_multiplier=2.0, surge_facility_id="f1")
        by_fac = {f.facility_id: f for f in build_stock_forecasts(facs, [med], [], histories, params)}
        assert by_fac["f1"].forecast_daily_demand == pytest.approx(4.0)
        assert by_fac["f2"].forecast_daily_demand == pytest.approx(2.0)
        assert "surge" in " ".join(by_fac["f1"].explanation.causal_factors).lower()

    def test_lead_time_delay_extends_effective_lead_time_and_reorder_point(self) -> None:
        fac, med = make_facility("f1", lead=5), make_medicine("m1")
        history = [ConsumptionHistory(facility_id="f1", medicine_id="m1", daily_usage=[2.0] * 14)]
        base = build_stock_forecasts([fac], [med], [], history, SimulationParams())[0]
        delayed = build_stock_forecasts([fac], [med], [], history, SimulationParams(lead_time_delay_days=4))[0]
        assert delayed.lead_time_days == base.lead_time_days + 4
        assert delayed.reorder_point_units > base.reorder_point_units

    def test_projection_and_explanation_are_consistent(self) -> None:
        fac, med = make_facility("f1", lead=7), make_medicine("m1")
        batches = [Batch(batch_id="B", facility_id="f1", medicine_id="m1", quantity=6, days_until_expiry=20)]
        history = [ConsumptionHistory(facility_id="f1", medicine_id="m1", daily_usage=[2.0] * 14)]
        (fc,) = build_stock_forecasts([fac], [med], batches, history, SimulationParams())
        assert fc.risk_level == "critical"
        assert fc.predicted_stockout_day == 3
        assert fc.projected_series[2] == 0.0
        assert len(fc.projected_series) == 14
        assert fc.explanation.headline.startswith("CRITICAL")
        assert "expiry watch window" in " ".join(fc.explanation.causal_factors)


def test_stable_id_is_deterministic_and_prefixed() -> None:
    assert stable_id("TRF", "a", "b") == stable_id("TRF", "a", "b")
    assert stable_id("TRF", "a", "b") != stable_id("TRF", "b", "a")
    assert stable_id("PO", "x").startswith("PO-")

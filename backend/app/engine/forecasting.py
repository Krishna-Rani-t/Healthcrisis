"""Predictive stockout intelligence.

Demand is forecast per (facility, medicine) with Holt's *damped-trend*
exponential smoothing. Smoothing parameters are selected by a small grid search
that minimises one-step-ahead squared error on the consumption history, and
the in-sample MAPE of that fit drives the confidence score shown to users.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from statistics import fmean, pstdev

from app.engine.common import (
    FORECAST_HORIZON_DAYS,
    MIN_DAILY_DEMAND,
    PROJECTION_DAYS,
    SERVICE_LEVEL_Z,
    PairKey,
    safe_days_of_stock,
)
from app.engine.explanations import explain_forecast
from app.models import (
    Batch,
    ConsumptionHistory,
    Facility,
    Medicine,
    RiskLevel,
    SimulationParams,
    StockForecast,
)

ALPHA_GRID: tuple[float, ...] = (0.2, 0.35, 0.5, 0.65, 0.8)
BETA_GRID: tuple[float, ...] = (0.05, 0.15, 0.3)
DAMPING_PHI = 0.9
SURGE_TREND_PCT = 18.0
SURGE_STD_MULTIPLE = 1.2
RECENT_WINDOW_DAYS = 5
MIN_SERIES_FOR_TREND = 3
DEFAULT_HISTORY: tuple[float, ...] = (1.0,) * 14
# Risk bands: critical when cover is at most this share of lead time (or under the absolute floor).
CRITICAL_LEAD_TIME_SHARE = 0.65
CRITICAL_MIN_DAYS = 2.0
# Surplus when cover exceeds both this many days and this multiple of the planning horizon.
SURPLUS_MIN_DAYS = 24.0
SURPLUS_HORIZON_MULTIPLE = 1.25


@dataclass(frozen=True)
class HoltFit:
    """Fitted state of a damped Holt model."""

    level: float
    trend: float
    alpha: float
    beta: float
    rmse: float
    mape_pct: float

    def forecast(self, horizon: int) -> list[float]:
        """Non-negative h-step-ahead forecasts for h = 1..horizon."""
        path: list[float] = []
        damp_sum = 0.0
        for step in range(1, horizon + 1):
            damp_sum += DAMPING_PHI**step
            path.append(max(0.0, self.level + damp_sum * self.trend))
        return path


@dataclass(frozen=True)
class DemandModel:
    """Demand statistics consumed by the rest of the engine."""

    baseline_avg: float
    forecast_daily: float
    residual_std: float
    trend_pct: float
    surge_detected: bool
    mape_pct: float


def _fit_once(series: list[float], alpha: float, beta: float) -> tuple[float, HoltFit]:
    """Run one damped-Holt pass; return (sum of squared one-step errors, fitted state)."""
    init_span = min(3, len(series) - 1)
    level, trend = series[0], (series[init_span] - series[0]) / init_span
    sse = ape_sum = 0.0
    ape_n = 0
    for actual in series[1:]:
        error = actual - (level + DAMPING_PHI * trend)
        sse += error * error
        if actual > 0:
            ape_sum += abs(error) / actual
            ape_n += 1
        new_level = alpha * actual + (1 - alpha) * (level + DAMPING_PHI * trend)
        trend = beta * (new_level - level) + (1 - beta) * DAMPING_PHI * trend
        level = new_level
    mape = round(100.0 * ape_sum / ape_n, 2) if ape_n else 0.0
    return sse, HoltFit(level, trend, alpha, beta, math.sqrt(sse / (len(series) - 1)), mape)


def fit_holt_damped(series: list[float]) -> HoltFit:
    """Grid-search a damped Holt model; falls back to a flat mean for short series."""
    if len(series) < MIN_SERIES_FOR_TREND:
        mean = fmean(series) if series else 0.0
        return HoltFit(mean, 0.0, 1.0, 0.0, pstdev(series) if len(series) > 1 else 0.0, 0.0)
    fits = (_fit_once(series, alpha, beta) for alpha in ALPHA_GRID for beta in BETA_GRID)
    return min(fits, key=lambda fit: fit[0])[1]


def compute_demand_metrics(daily_usage: list[float], surge_multiplier: float = 1.0) -> DemandModel:
    """Fit the demand model and derive trend / surge signals."""
    if not daily_usage:
        return DemandModel(0.0, MIN_DAILY_DEMAND, 0.0, 0.0, False, 0.0)

    baseline_avg = fmean(daily_usage)
    raw_std = pstdev(daily_usage) if len(daily_usage) > 1 else 0.0

    window = min(RECENT_WINDOW_DAYS, len(daily_usage))
    recent_avg = fmean(daily_usage[-window:])
    older = daily_usage[:-window] or daily_usage
    older_avg = fmean(older)
    trend_pct = ((recent_avg - older_avg) / older_avg * 100.0) if older_avg > 0 else 0.0

    fit = fit_holt_damped(daily_usage)
    horizon_mean = fmean(fit.forecast(FORECAST_HORIZON_DAYS))
    forecast_daily = max(MIN_DAILY_DEMAND, round(horizon_mean * surge_multiplier, 2))

    surge_detected = (
        surge_multiplier > 1.05
        or trend_pct >= SURGE_TREND_PCT
        or (raw_std > 0 and recent_avg > baseline_avg + SURGE_STD_MULTIPLE * raw_std)
    )
    return DemandModel(
        baseline_avg=round(baseline_avg, 2),
        forecast_daily=forecast_daily,
        residual_std=round(fit.rmse * surge_multiplier, 3),
        trend_pct=round(trend_pct, 1),
        surge_detected=surge_detected,
        mape_pct=fit.mape_pct,
    )


def classify_risk(
    days_of_stock: float,
    lead_time_days: int,
    safety_days: int,
    on_hand_units: int,
    planning_horizon_days: int,
) -> RiskLevel:
    """Map coverage against lead time and safety buffer onto a risk band."""
    if on_hand_units <= 0 or days_of_stock <= max(CRITICAL_MIN_DAYS, lead_time_days * CRITICAL_LEAD_TIME_SHARE):
        return "critical"
    if days_of_stock < lead_time_days:
        return "high"
    if days_of_stock < lead_time_days + safety_days:
        return "moderate"
    if days_of_stock >= max(SURPLUS_MIN_DAYS, planning_horizon_days * SURPLUS_HORIZON_MULTIPLE):
        return "surplus"
    return "healthy"


def _surge_multiplier(params: SimulationParams, facility_id: str, medicine_id: str) -> float:
    targets_facility = params.surge_facility_id in (None, facility_id)
    targets_medicine = params.surge_medicine_id in (None, medicine_id)
    return params.demand_surge_multiplier if targets_facility and targets_medicine else 1.0


def _projection(on_hand: int, daily_demand: float) -> list[float]:
    return [round(max(0.0, on_hand - daily_demand * day), 1) for day in range(1, PROJECTION_DAYS + 1)]


def build_stock_forecasts(
    facilities: list[Facility],
    medicines: list[Medicine],
    batches: list[Batch],
    histories: list[ConsumptionHistory],
    params: SimulationParams,
) -> list[StockForecast]:
    """Forecast every stocked (facility, medicine) pair in a single pass."""
    history_by_pair: dict[PairKey, list[float]] = {(h.facility_id, h.medicine_id): h.daily_usage for h in histories}
    usable_batches: dict[PairKey, list[Batch]] = defaultdict(list)
    for batch in batches:
        if batch.quantity > 0 and batch.days_until_expiry > 0:
            usable_batches[(batch.facility_id, batch.medicine_id)].append(batch)

    forecasts: list[StockForecast] = []
    for fac in facilities:
        for med in medicines:
            key = (fac.id, med.id)
            if key not in history_by_pair and key not in usable_batches:
                continue  # medicine is not stocked at this facility
            if med.cold_chain_required and not fac.has_cold_chain:
                continue  # cannot be stored here, so it is not a stockout risk
            forecasts.append(_forecast_pair(fac, med, usable_batches.get(key, []), history_by_pair.get(key), params))
    return forecasts


def _forecast_pair(
    fac: Facility,
    med: Medicine,
    pair_batches: list[Batch],
    history: list[float] | None,
    params: SimulationParams,
) -> StockForecast:
    on_hand = sum(b.quantity for b in pair_batches)
    expiring_soon = sum(b.quantity for b in pair_batches if b.days_until_expiry <= params.expiry_threshold_days)
    daily_usage = list(history) if history else list(DEFAULT_HISTORY)
    multiplier = _surge_multiplier(params, fac.id, med.id)
    demand = compute_demand_metrics(daily_usage, surge_multiplier=multiplier)

    lead_time = fac.lead_time_days + params.lead_time_delay_days
    variability_buffer = SERVICE_LEVEL_Z * demand.residual_std * math.sqrt(lead_time)
    safety_stock = math.ceil(max(demand.forecast_daily * params.safety_days, variability_buffer))
    reorder_point = math.ceil(demand.forecast_daily * lead_time + safety_stock)
    days_of_stock = safe_days_of_stock(on_hand, demand.forecast_daily)
    stockout_day = math.floor(days_of_stock) if days_of_stock <= params.planning_horizon_days else None
    risk = classify_risk(days_of_stock, lead_time, params.safety_days, on_hand, params.planning_horizon_days)

    explanation = explain_forecast(
        fac=fac,
        med=med,
        on_hand=on_hand,
        expiring_soon=expiring_soon,
        demand=demand,
        days_of_stock=days_of_stock,
        lead_time=lead_time,
        safety_stock=safety_stock,
        risk=risk,
        multiplier=multiplier,
    )
    return StockForecast(
        facility_id=fac.id,
        facility_name=fac.name,
        medicine_id=med.id,
        medicine_name=med.name,
        on_hand_units=on_hand,
        expiring_soon_units=expiring_soon,
        avg_daily_demand=demand.baseline_avg,
        forecast_daily_demand=demand.forecast_daily,
        demand_std=round(demand.residual_std, 2),
        trend_pct=demand.trend_pct,
        surge_detected=demand.surge_detected,
        days_of_stock=days_of_stock,
        lead_time_days=lead_time,
        safety_stock_units=safety_stock,
        reorder_point_units=reorder_point,
        risk_level=risk,
        predicted_stockout_day=stockout_day,
        forecast_mape_pct=demand.mape_pct,
        historical_series=[round(v, 2) for v in daily_usage[-PROJECTION_DAYS:]],
        projected_series=_projection(on_hand, demand.forecast_daily),
        explanation=explanation,
    )

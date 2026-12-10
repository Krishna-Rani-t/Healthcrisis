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
    clamp,
    safe_days_of_stock,
)
from app.models import (
    Batch,
    ConsumptionHistory,
    DecisionExplanation,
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
DEFAULT_HISTORY: tuple[float, ...] = (1.0,) * 14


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


def fit_holt_damped(series: list[float]) -> HoltFit:
    """Grid-search a damped Holt model; falls back to a flat mean for short series."""
    n = len(series)
    if n < 3:
        mean = fmean(series) if series else 0.0
        return HoltFit(mean, 0.0, 1.0, 0.0, pstdev(series) if n > 1 else 0.0, 0.0)

    init_span = min(3, n - 1)
    init_trend = (series[init_span] - series[0]) / init_span
    best: HoltFit | None = None
    best_sse = math.inf

    for alpha in ALPHA_GRID:
        for beta in BETA_GRID:
            level, trend = series[0], init_trend
            sse = 0.0
            ape_sum = 0.0
            ape_n = 0
            for actual in series[1:]:
                predicted = level + DAMPING_PHI * trend
                error = actual - predicted
                sse += error * error
                if actual > 0:
                    ape_sum += abs(error) / actual
                    ape_n += 1
                new_level = alpha * actual + (1 - alpha) * (level + DAMPING_PHI * trend)
                trend = beta * (new_level - level) + (1 - beta) * DAMPING_PHI * trend
                level = new_level
            if sse < best_sse:
                best_sse = sse
                best = HoltFit(
                    level=level,
                    trend=trend,
                    alpha=alpha,
                    beta=beta,
                    rmse=math.sqrt(sse / (n - 1)),
                    mape_pct=round(100.0 * ape_sum / ape_n, 2) if ape_n else 0.0,
                )
    if best is None:  # pragma: no cover - the parameter grid is never empty
        raise RuntimeError("Holt grid search produced no fit")
    return best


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
    if on_hand_units <= 0 or days_of_stock <= max(2.0, lead_time_days * 0.65):
        return "critical"
    if days_of_stock < lead_time_days:
        return "high"
    if days_of_stock < lead_time_days + safety_days:
        return "moderate"
    if days_of_stock >= max(24.0, planning_horizon_days * 1.25):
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


_BASE_CONFIDENCE: dict[RiskLevel, float] = {
    "critical": 0.95,
    "high": 0.92,
    "moderate": 0.88,
    "surplus": 0.93,
    "healthy": 0.92,
}


def confidence_from_accuracy(base: float, mape_pct: float) -> float:
    """Discount a base confidence by the model's backtest error (capped at 30 %)."""
    return round(clamp(base * (1.0 - min(mape_pct, 30.0) / 100.0), 0.5, 0.98), 2)


def explain_forecast(
    *,
    fac: Facility,
    med: Medicine,
    on_hand: int,
    expiring_soon: int,
    demand: DemandModel,
    days_of_stock: float,
    lead_time: int,
    safety_stock: int,
    risk: RiskLevel,
    multiplier: float,
) -> DecisionExplanation:
    """Build a human-readable causal explanation for a forecast."""
    unit = med.unit
    rate = demand.forecast_daily
    factors = [
        f"Usable stock: {on_hand} {unit}; forecast consumption {rate:.2f} {unit}/day "
        f"(Holt damped-trend model, backtest MAPE {demand.mape_pct:.1f}%).",
        f"Effective supplier lead time: {lead_time} days; safety buffer {safety_stock} {unit}.",
    ]
    if demand.surge_detected:
        factors.append(
            f"Demand surge detected: recent trend {demand.trend_pct:+.1f}%, scenario multiplier {multiplier:.2f}x."
        )
    if expiring_soon:
        factors.append(f"{expiring_soon} {unit} sit in batches inside the expiry watch window.")

    templates: dict[RiskLevel, tuple[str, str, str, str]] = {
        "critical": (
            f"CRITICAL: {fac.name} will stock out of {med.name} in {days_of_stock:.1f} days",
            f"{fac.name} holds only {on_hand} {unit}. At {rate:.2f}/day it depletes in {days_of_stock:.1f} days, "
            f"faster than the {lead_time}-day supplier lead time, so a normal order cannot arrive in time.",
            "Trigger an inter-facility transfer now; raise an emergency order if network surplus cannot close the gap.",
            f"Prevents a patient-care stockout expected within {max(1, round(days_of_stock))} days.",
        ),
        "high": (
            f"HIGH RISK: {fac.name} {med.name} coverage {days_of_stock:.1f}d is below lead time {lead_time}d",
            f"Remaining coverage ({days_of_stock:.1f} days) is shorter than the {lead_time}-day procurement cycle, "
            "leaving a gap unless stock arrives from another facility first.",
            "Match with a surplus facility or expedite replenishment.",
            "Closes the exposure window before the next supplier delivery.",
        ),
        "moderate": (
            f"WATCH: {fac.name} {med.name} is entering its safety buffer ({days_of_stock:.1f} days left)",
            f"Stock covers the {lead_time}-day lead time but dips into the {safety_stock}-unit safety buffer.",
            "Schedule a replenishment order before the reorder point is reached.",
            "Keeps a buffer against unexpected demand spikes.",
        ),
        "surplus": (
            f"SURPLUS: {fac.name} holds {days_of_stock:.1f} days of {med.name} ({on_hand} {unit})",
            f"Inventory far exceeds local demand ({rate:.2f}/day). "
            + (
                f"{expiring_soon} {unit} risk expiring unless redistributed."
                if expiring_soon
                else "Eligible to support facilities facing shortages."
            ),
            "Offer excess units to nearby facilities with predicted shortages.",
            "Turns idle inventory into coverage and cuts expiry waste.",
        ),
        "healthy": (
            f"HEALTHY: {fac.name} {med.name} balanced at {days_of_stock:.1f} days of stock",
            f"On-hand supply ({on_hand} {unit}) covers lead time and safety buffer.",
            "No intervention needed; continue first-expired-first-out (FEFO) dispensing.",
            "Stable continuity of care.",
        ),
    }
    headline, why, action, impact = templates[risk]
    return DecisionExplanation(
        headline=headline,
        why_summary=why,
        causal_factors=factors,
        recommended_action=action,
        expected_impact=impact,
        confidence_score=confidence_from_accuracy(_BASE_CONFIDENCE[risk], demand.mape_pct),
    )

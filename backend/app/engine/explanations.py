"""Human-readable decision explanations (headline, why, causal factors, action, impact).

Kept separate from the numerical engine so wording can evolve without touching
forecasting or allocation logic.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.engine.common import clamp
from app.models import Batch, DecisionExplanation, Facility, Medicine, RiskLevel, Route, StockForecast

if TYPE_CHECKING:
    from app.engine.forecasting import DemandModel


def _count(quantity: int, unit: str) -> str:
    """``_count(1, "vials") -> "1 vial"`` (units are stored in plural form)."""
    return f"{quantity} {unit[:-1]}" if quantity == 1 and unit.endswith("s") else f"{quantity} {unit}"


CONFIDENCE_ON_TIME = 0.93
CONFIDENCE_EXPEDITED = 0.82
MAX_ERROR_DISCOUNT_PCT = 30.0
CONFIDENCE_FLOOR = 0.5
CONFIDENCE_CEILING = 0.98

_BASE_CONFIDENCE: dict[RiskLevel, float] = {
    "critical": 0.95,
    "high": 0.92,
    "moderate": 0.88,
    "surplus": 0.93,
    "healthy": 0.92,
}


def confidence_from_accuracy(base: float, mape_pct: float) -> float:
    """Discount a base confidence by the model's backtest error (capped at 30 %)."""
    discount = min(mape_pct, MAX_ERROR_DISCOUNT_PCT) / 100.0
    return round(clamp(base * (1.0 - discount), CONFIDENCE_FLOOR, CONFIDENCE_CEILING), 2)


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


def explain_transfer(
    *,
    qty: int,
    rescued: int,
    med: Medicine,
    donor_fac: Facility,
    rec_fac: Facility,
    batch: Batch,
    route: Route,
    recipient: StockForecast,
    donor_before: float,
    rec_before: float,
    rec_after: float,
    arrives_in_time: bool,
) -> DecisionExplanation:
    unit = med.unit
    donor_clause = (
        f"{donor_fac.name} holds surplus ({donor_before:.1f} days of cover), including {_count(rescued, unit)} in "
        f"batch {batch.batch_id} that would expire in {batch.days_until_expiry} days before local use."
        if rescued
        else f"{donor_fac.name} holds surplus ({donor_before:.1f} days of cover) and can spare {qty} {unit} "
        "without breaching its own safety buffer."
    )
    courier = "cold-chain courier" if med.cold_chain_required else "regional medical shuttle"
    return DecisionExplanation(
        headline=f"Transfer {qty} {unit} of {med.name}: {donor_fac.name} -> {rec_fac.name}",
        why_summary=(
            f"{rec_fac.name} faces a predicted shortage ({rec_before:.1f} days left vs "
            f"{recipient.lead_time_days}-day supplier lead time). {donor_clause}"
        ),
        causal_factors=[
            f"Recipient demand {recipient.forecast_daily_demand:.2f} {unit}/day; cover rises "
            f"{rec_before:.1f}d -> {rec_after:.1f}d.",
            f"Batch {batch.batch_id} expires in {batch.days_until_expiry} days; {rescued} {unit} saved from waste.",
            f"Corridor {donor_fac.name} <-> {rec_fac.name}: {route.distance_km:.0f} km, "
            f"{route.transit_days:.1f} days in transit.",
        ],
        recommended_action=f"Approve dispatch of {qty} {unit} from batch {batch.batch_id} via {courier}.",
        expected_impact=(
            f"Extends {rec_fac.name} cover by +{max(0.0, rec_after - rec_before):.1f} days and avoids "
            f"${rescued * med.unit_cost:,.0f} of expiry loss."
        ),
        confidence_score=CONFIDENCE_ON_TIME if arrives_in_time else CONFIDENCE_EXPEDITED,
    )

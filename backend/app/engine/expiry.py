"""Medicine expiry intelligence.

Simulates First-Expired-First-Out (FEFO) dispensing batch by batch to find the
exact number of units in each batch that local demand cannot consume before the
batch expires. Those units are avoidable waste, so they are prime candidates
for redistribution.
"""

from __future__ import annotations

from collections import defaultdict

from app.engine.common import IMMEDIATE_EXPIRY_DAYS, PairKey
from app.models import (
    Batch,
    ExpiryRiskItem,
    ExpirySeverity,
    Facility,
    Medicine,
    SimulationParams,
    StockForecast,
)

_SEVERITY_RANK: dict[ExpirySeverity, int] = {"immediate": 0, "warning": 1, "watch": 2}


def simulate_fefo(batches: list[Batch], daily_demand: float) -> dict[str, tuple[float, int]]:
    """Return ``{batch_id: (units consumed before expiry, unconsumable units)}``.

    Batches are consumed strictly in expiry order; each batch can only be drawn
    down between the moment the previous batches are exhausted and its own
    expiry day.
    """
    results: dict[str, tuple[float, int]] = {}
    current_day = 0.0
    for batch in sorted(batches, key=lambda b: b.days_until_expiry):
        if batch.days_until_expiry <= 0 or daily_demand <= 0:
            results[batch.batch_id] = (0.0, batch.quantity)
            continue
        available_days = max(0.0, batch.days_until_expiry - current_day)
        consumable = min(float(batch.quantity), available_days * daily_demand)
        current_day += consumable / daily_demand
        results[batch.batch_id] = (consumable, max(0, batch.quantity - round(consumable)))
    return results


def _severity(days_until_expiry: int, unconsumable: int, threshold: int) -> ExpirySeverity | None:
    if unconsumable > 0 and days_until_expiry <= IMMEDIATE_EXPIRY_DAYS:
        return "immediate"
    if days_until_expiry <= threshold:
        return "warning" if unconsumable > 0 else "watch"
    if unconsumable > 0 and days_until_expiry <= threshold * 2:
        return "watch"
    return None  # long-dated and fully consumable: nothing to flag


def analyze_batch_expiry(
    facilities: list[Facility],
    medicines: list[Medicine],
    batches: list[Batch],
    forecasts: list[StockForecast],
    params: SimulationParams,
) -> tuple[list[ExpiryRiskItem], dict[str, int]]:
    """FEFO-simulate every stocked pair and flag batches at risk of expiring.

    Returns the ranked watch-list and a ``batch_id -> unconsumable units`` map
    used by the redistribution matcher.
    """
    fac_by_id = {f.id: f for f in facilities}
    med_by_id = {m.id: m for m in medicines}
    demand_by_pair = {(f.facility_id, f.medicine_id): f.forecast_daily_demand for f in forecasts}

    grouped: dict[PairKey, list[Batch]] = defaultdict(list)
    for batch in batches:
        if batch.quantity > 0:
            grouped[(batch.facility_id, batch.medicine_id)].append(batch)

    items: list[ExpiryRiskItem] = []
    unconsumable_by_batch: dict[str, int] = {}

    for (fac_id, med_id), pair_batches in grouped.items():
        fac, med = fac_by_id[fac_id], med_by_id[med_id]
        daily_demand = demand_by_pair.get((fac_id, med_id), 0.0)
        fefo = simulate_fefo(pair_batches, daily_demand)

        for batch in pair_batches:
            consumed, unconsumable = fefo[batch.batch_id]
            unconsumable_by_batch[batch.batch_id] = unconsumable
            severity = _severity(batch.days_until_expiry, unconsumable, params.expiry_threshold_days)
            if severity is None:
                continue
            if unconsumable > 0:
                action = (
                    f"Redistribute {unconsumable} {med.unit} from {batch.batch_id}: local demand "
                    f"({daily_demand:.1f}/day) will use only {round(consumed)} {med.unit} before expiry."
                )
            else:
                action = (
                    f"Keep {batch.batch_id} at the front of the FEFO queue; local demand clears all "
                    f"{batch.quantity} {med.unit} within {batch.days_until_expiry} days."
                )
            items.append(
                ExpiryRiskItem(
                    batch_id=batch.batch_id,
                    facility_id=fac.id,
                    facility_name=fac.name,
                    medicine_id=med.id,
                    medicine_name=med.name,
                    quantity=batch.quantity,
                    days_until_expiry=batch.days_until_expiry,
                    projected_local_consumption_before_expiry=round(consumed, 1),
                    unconsumable_surplus_units=unconsumable,
                    waste_value_at_risk=round(unconsumable * med.unit_cost, 2),
                    severity=severity,
                    recommended_action=action,
                )
            )

    items.sort(key=lambda i: (_SEVERITY_RANK[i.severity], -i.unconsumable_surplus_units, i.days_until_expiry))
    return items, unconsumable_by_batch

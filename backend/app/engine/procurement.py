"""Intelligent procurement planning.

Purchase recommendations are *net-aware*: they run after redistribution, so
inbound transfers reduce what must be bought, outbound transfers and stock that
will expire unused increase it. Orders use an (s, S) policy: order when the
effective inventory position drops below the reorder point ``s`` and top it up
to cover lead time + safety buffer + one review cycle (``S``).
"""

from __future__ import annotations

import math
from collections import Counter

from app.engine.common import (
    MIN_ORDER_UNITS,
    PACK_SIZE,
    REVIEW_CYCLE_DAYS,
    PairKey,
    safe_days_of_stock,
    stable_id,
)
from app.models import (
    DecisionExplanation,
    ExpiryRiskItem,
    Facility,
    Medicine,
    ProcurementRecommendation,
    ProcurementUrgency,
    SimulationParams,
    StockForecast,
    TransferProposal,
)

_URGENCY_RANK: dict[ProcurementUrgency, int] = {"emergency": 0, "scheduled": 1, "monitor": 2}
PLAN_CONFIDENCE = 0.9


def round_to_pack(units: int) -> int:
    """Round an order up to the nearest pack multiple, respecting the minimum order."""
    return math.ceil(max(MIN_ORDER_UNITS, units) / PACK_SIZE) * PACK_SIZE


def _urgency(net_days: float, lead_time: int, safety_days: int) -> tuple[ProcurementUrgency, int]:
    if net_days < lead_time:
        return "emergency", 0
    if net_days < lead_time + safety_days:
        return "scheduled", max(0, math.floor(net_days - lead_time))
    return "monitor", max(1, math.floor(net_days - lead_time))


def generate_procurement_recommendations(
    facilities: list[Facility],
    medicines: list[Medicine],
    forecasts: list[StockForecast],
    expiry_risks: list[ExpiryRiskItem],
    transfers: list[TransferProposal],
    params: SimulationParams,
) -> list[ProcurementRecommendation]:
    """Create purchase orders for pairs whose net position is below the reorder point."""
    fac_by_id = {f.id: f for f in facilities}
    med_by_id = {m.id: m for m in medicines}

    inbound: Counter[PairKey] = Counter()
    outbound: Counter[PairKey] = Counter()
    for tr in transfers:
        if tr.status != "rejected":
            inbound[(tr.to_facility_id, tr.medicine_id)] += tr.quantity
            outbound[(tr.from_facility_id, tr.medicine_id)] += tr.quantity

    expiring: Counter[PairKey] = Counter()
    for item in expiry_risks:
        expiring[(item.facility_id, item.medicine_id)] += item.unconsumable_surplus_units

    recs: list[ProcurementRecommendation] = []
    for fc in forecasts:
        key = (fc.facility_id, fc.medicine_id)
        fac, med = fac_by_id[fc.facility_id], med_by_id[fc.medicine_id]
        # Outbound transfers are drawn from doomed stock first, so they offset expiry loss.
        unusable = max(0, expiring[key] - outbound[key])
        effective = max(0, fc.on_hand_units + inbound[key] - outbound[key] - unusable)
        if effective >= fc.reorder_point_units:
            continue

        lead_time = fc.lead_time_days
        cover_days = lead_time + params.safety_days + REVIEW_CYCLE_DAYS
        target_position = math.ceil(fc.forecast_daily_demand * cover_days)
        order_qty = round_to_pack(target_position - effective)
        net_days = safe_days_of_stock(effective, fc.forecast_daily_demand)
        urgency, order_by_day = _urgency(net_days, lead_time, params.safety_days)
        cost = round(order_qty * med.unit_cost, 2)

        explanation = DecisionExplanation(
            headline=f"{urgency.upper()} PO: order {order_qty} {med.unit} of {med.name} for {fac.name}",
            why_summary=(
                f"After network transfers (+{inbound[key]}/-{outbound[key]} {med.unit}), {fac.name}'s usable "
                f"position is {effective} {med.unit} ({net_days:.1f} days), below its reorder point of "
                f"{fc.reorder_point_units} {med.unit} for a {lead_time}-day supplier lead time."
            ),
            causal_factors=[
                f"On hand {fc.on_hand_units} | inbound +{inbound[key]} | outbound -{outbound[key]} | "
                f"expiring unused -{unusable}.",
                f"Forecast demand {fc.forecast_daily_demand:.2f} {med.unit}/day over {lead_time}d lead time "
                f"+ {params.safety_days}d safety + {REVIEW_CYCLE_DAYS}d review cycle.",
                f"Estimated cost ${cost:,.2f} at ${med.unit_cost:.2f}/{med.unit}.",
            ],
            recommended_action=(
                "Place an expedited purchase order today."
                if urgency == "emergency"
                else f"Issue a standard purchase order within {order_by_day} days."
            ),
            expected_impact=f"Restores {cover_days} days of supply resilience at {fac.name}.",
            confidence_score=PLAN_CONFIDENCE,
        )
        recs.append(
            ProcurementRecommendation(
                id=stable_id("PO", fac.id, med.id),
                facility_id=fac.id,
                facility_name=fac.name,
                medicine_id=med.id,
                medicine_name=med.name,
                current_on_hand=fc.on_hand_units,
                inbound_transfer_units=inbound[key],
                outbound_transfer_units=outbound[key],
                expiring_unusable_units=unusable,
                lead_time_days=lead_time,
                recommended_order_qty=order_qty,
                estimated_cost=cost,
                urgency=urgency,
                order_by_day=order_by_day,
                explanation=explanation,
            )
        )

    recs.sort(key=lambda r: (_URGENCY_RANK[r.urgency], r.order_by_day, -r.estimated_cost))
    return recs

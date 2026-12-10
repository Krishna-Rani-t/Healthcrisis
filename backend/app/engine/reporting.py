"""Network-level reporting: KPIs, facility roll-ups and the plain-language executive brief."""

from __future__ import annotations

from typing import Final

from app.data_presets import ScenarioPreset
from app.models import (
    ExpiryRiskItem,
    FacilityHealthSummary,
    NetworkKPIs,
    ProcurementRecommendation,
    StockForecast,
    TransferProposal,
)

SHORTAGE_RISKS: Final = frozenset({"critical", "high"})
# Resilience index: 100 minus penalties for uncovered shortages and critical items, clamped.
RESILIENCE_UNCOVERED_PENALTY: Final = 140.0
RESILIENCE_CRITICAL_PENALTY: Final = 2.5
RESILIENCE_FLOOR: Final = 15.0
RESILIENCE_CEILING: Final = 99.5


def resilience_score(forecasts: list[StockForecast], covered_pairs: set[tuple[str, str]]) -> float:
    """Share of the network still exposed to shortages after the proposed transfers."""
    critical = sum(1 for f in forecasts if f.risk_level == "critical")
    uncovered = sum(
        1 for f in forecasts if f.risk_level in SHORTAGE_RISKS and (f.facility_id, f.medicine_id) not in covered_pairs
    )
    raw = (
        100.0
        - (uncovered / max(1, len(forecasts))) * RESILIENCE_UNCOVERED_PENALTY
        - critical * RESILIENCE_CRITICAL_PENALTY
    )
    return round(max(RESILIENCE_FLOOR, min(RESILIENCE_CEILING, raw)), 1)


def compute_kpis(
    forecasts: list[StockForecast],
    expiry_risks: list[ExpiryRiskItem],
    proposals: list[TransferProposal],
    procurements: list[ProcurementRecommendation],
) -> NetworkKPIs:
    """Headline indicators shown in the KPI strip (rejected items are excluded)."""
    active = [p for p in proposals if p.status != "rejected"]
    covered_pairs = {(p.to_facility_id, p.medicine_id) for p in active}
    active_pos = [po for po in procurements if po.status != "rejected"]
    return NetworkKPIs(
        critical_stockout_risks=sum(1 for f in forecasts if f.risk_level == "critical"),
        high_stockout_risks=sum(1 for f in forecasts if f.risk_level == "high"),
        total_units_at_expiry_risk=sum(e.unconsumable_surplus_units for e in expiry_risks),
        total_waste_value_at_risk=round(sum(e.waste_value_at_risk for e in expiry_risks), 2),
        proposed_transfer_units=sum(p.quantity for p in active),
        expiry_units_rescued_by_transfers=sum(p.expiry_units_rescued for p in active),
        stockout_alerts_resolved_by_transfers=len(covered_pairs),
        recommended_procurement_units=sum(po.recommended_order_qty for po in active_pos),
        recommended_procurement_cost=round(sum(po.estimated_cost for po in active_pos), 2),
        network_resilience_score=resilience_score(forecasts, covered_pairs),
    )


def build_facility_summaries(
    preset: ScenarioPreset,
    forecasts: list[StockForecast],
    expiry_risks: list[ExpiryRiskItem],
) -> list[FacilityHealthSummary]:
    """Per-facility roll-up used by the network map."""
    summaries: list[FacilityHealthSummary] = []
    for fac in preset.facilities:
        risks = [f.risk_level for f in forecasts if f.facility_id == fac.id]
        critical, high = risks.count("critical"), risks.count("high")
        expiring = sum(e.unconsumable_surplus_units for e in expiry_risks if e.facility_id == fac.id)
        status = "critical" if critical else ("warning" if high or expiring else "healthy")
        summaries.append(
            FacilityHealthSummary(
                facility_id=fac.id,
                facility_name=fac.name,
                facility_type=fac.facility_type,
                region=fac.region,
                x=fac.x,
                y=fac.y,
                has_cold_chain=fac.has_cold_chain,
                lead_time_days=fac.lead_time_days,
                critical_count=critical,
                high_risk_count=high,
                surplus_count=risks.count("surplus"),
                expiring_units=expiring,
                overall_status=status,
            )
        )
    return summaries


def build_executive_brief(
    preset: ScenarioPreset,
    kpis: NetworkKPIs,
    forecasts: list[StockForecast],
    expiry_risks: list[ExpiryRiskItem],
    proposals: list[TransferProposal],
    procurements: list[ProcurementRecommendation],
) -> list[str]:
    """Plain-language summary of the most important decisions right now."""
    brief: list[str] = []
    critical = min((f for f in forecasts if f.risk_level == "critical"), key=lambda f: f.days_of_stock, default=None)
    if critical is not None:
        brief.append(
            f"Stockout alert: {critical.facility_name} has {critical.days_of_stock:.1f} days of "
            f"{critical.medicine_name} left ({critical.on_hand_units} units) against a "
            f"{critical.lead_time_days}-day supplier lead time."
        )
    if proposals:
        brief.append(
            f"Redistribution: {len(proposals)} transfer proposals move {kpis.proposed_transfer_units} units, "
            f"covering {kpis.stockout_alerts_resolved_by_transfers} shortage points and rescuing "
            f"{kpis.expiry_units_rescued_by_transfers} units that would otherwise expire."
        )
    worst = max(expiry_risks, key=lambda e: e.unconsumable_surplus_units, default=None)
    if worst is not None and worst.unconsumable_surplus_units > 0:
        brief.append(
            f"Expiry watch: batch {worst.batch_id} at {worst.facility_name} ({worst.medicine_name}) has "
            f"{worst.unconsumable_surplus_units} units local demand cannot use before it expires in "
            f"{worst.days_until_expiry} days."
        )
    emergency = sum(1 for p in procurements if p.urgency == "emergency")
    if emergency:
        brief.append(
            f"Procurement: {emergency} emergency purchase order(s) needed where network surplus cannot cover "
            "lead-time demand."
        )
    return brief or [f"{preset.name} is balanced: no critical stockout or wastage alerts."]

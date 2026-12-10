"""Stateful orchestrator that chains the engine stages and keeps human decisions.

Stages: forecast demand -> FEFO expiry simulation -> constrained redistribution
-> net-aware procurement -> KPIs + executive brief.

Human-in-the-loop decisions (approve / reject / quantity edits) are stored
against *stable* proposal IDs, so they survive every re-run of the analysis.
All public methods are guarded by a re-entrant lock because FastAPI executes
sync endpoints concurrently in a thread pool.
"""

from __future__ import annotations

import threading
from collections import deque
from collections.abc import Mapping
from datetime import UTC, datetime

from app.data_presets import DEFAULT_PRESET_ID, ScenarioPreset, get_all_presets, list_preset_info
from app.engine.common import ACTION_LOG_LIMIT, InvalidActionError, UnknownEntityError
from app.engine.expiry import analyze_batch_expiry
from app.engine.forecasting import build_stock_forecasts
from app.engine.procurement import generate_procurement_recommendations
from app.engine.redistribution import generate_redistribution_proposals
from app.models import (
    Batch,
    ExpiryRiskItem,
    FacilityHealthSummary,
    NetworkAnalysisResponse,
    NetworkKPIs,
    PresetInfo,
    ProcurementAction,
    ProcurementRecommendation,
    ProcurementStatus,
    ProposalStatus,
    SimulationParams,
    StockForecast,
    TransferAction,
    TransferProposal,
)


def _with_quantity(proposal: TransferProposal, qty: int) -> TransferProposal:
    """Return a copy of ``proposal`` re-scaled to ``qty`` units (days of stock are linear in units)."""
    qty = max(1, min(qty, proposal.max_quantity))
    if qty == proposal.quantity:
        return proposal
    ratio = qty / proposal.quantity
    rec_gain = (proposal.recipient_days_of_stock_after - proposal.recipient_days_of_stock_before) * ratio
    donor_loss = (proposal.donor_days_of_stock_before - proposal.donor_days_of_stock_after) * ratio
    return proposal.model_copy(
        update={
            "quantity": qty,
            "recipient_days_of_stock_after": round(proposal.recipient_days_of_stock_before + rec_gain, 1),
            "donor_days_of_stock_after": round(proposal.donor_days_of_stock_before - donor_loss, 1),
            "stockout_days_prevented": round(max(0.0, rec_gain), 1),
            "expiry_units_rescued": min(qty, proposal.expiry_units_rescued),
        }
    )


class SupplyIntelligenceEngine:
    """Runs the analysis pipeline and applies authorised human actions."""

    def __init__(
        self,
        presets: Mapping[str, ScenarioPreset] | None = None,
        default_preset_id: str = DEFAULT_PRESET_ID,
    ) -> None:
        self._presets = presets if presets is not None else get_all_presets()
        self._lock = threading.RLock()
        self._action_log: deque[str] = deque(maxlen=ACTION_LOG_LIMIT)
        self._transfer_status: dict[str, ProposalStatus] = {}
        self._transfer_qty: dict[str, int] = {}
        self._procurement_status: dict[str, ProcurementStatus] = {}
        self._last_analysis: NetworkAnalysisResponse | None = None
        self._load_preset(default_preset_id)

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    def list_presets(self) -> list[PresetInfo]:
        return list_preset_info()

    def reset(self, preset_id: str | None = None) -> NetworkAnalysisResponse:
        with self._lock:
            self._load_preset(preset_id or self._active_preset_id)
            return self._run()

    def run_analysis(self, params: SimulationParams | None = None) -> NetworkAnalysisResponse:
        with self._lock:
            if params is not None:
                if params.preset_id != self._active_preset_id:
                    self._load_preset(params.preset_id)
                self._validate_params(params)
                self._params = params
            return self._run()

    def get_current_analysis(self) -> NetworkAnalysisResponse:
        with self._lock:
            return self._last_analysis if self._last_analysis is not None else self._run()

    def apply_transfer_action(
        self, proposal_id: str, action: TransferAction, quantity: int | None = None
    ) -> NetworkAnalysisResponse:
        with self._lock:
            target = self._find_transfer(proposal_id)
            if action == "update_qty":
                self._update_quantity(target, quantity)
            elif action == "approve":
                self._require_not_rejected(target, "approve")
                self._transfer_status[target.id] = "approved"
                self._log(
                    f"Approved {target.id}: {target.quantity} x {target.medicine_name} "
                    f"({target.from_facility_name} -> {target.to_facility_name})."
                )
            elif action == "reject":
                self._transfer_status[target.id] = "rejected"
                self._log(f"Rejected {target.id} ({target.medicine_name}).")
            else:  # execute
                self._execute_transfer(target)
            return self._run()

    def apply_procurement_action(self, rec_id: str, action: ProcurementAction) -> NetworkAnalysisResponse:
        with self._lock:
            current = self.get_current_analysis()
            target = next((r for r in current.procurement_recommendations if r.id == rec_id), None)
            if target is None:
                raise UnknownEntityError(f"Procurement recommendation {rec_id} not found")
            status: ProcurementStatus = "approved" if action == "approve" else "rejected"
            self._procurement_status[rec_id] = status
            self._log(
                f"{status.capitalize()} {rec_id}: {target.recommended_order_qty} x {target.medicine_name} "
                f"for {target.facility_name}."
            )
            return self._run()

    # ------------------------------------------------------------------ #
    # State management
    # ------------------------------------------------------------------ #
    def _load_preset(self, preset_id: str) -> None:
        if preset_id not in self._presets:
            raise UnknownEntityError(f"Unknown preset_id: {preset_id}")
        self._active_preset_id = preset_id
        self._params = SimulationParams(preset_id=preset_id)
        self._batches: list[Batch] = [b.model_copy() for b in self._presets[preset_id].batches]
        self._transfer_status.clear()
        self._transfer_qty.clear()
        self._procurement_status.clear()
        self._action_log.clear()
        self._last_analysis = None

    def _validate_params(self, params: SimulationParams) -> None:
        preset = self._presets[self._active_preset_id]
        facility_ids = {f.id for f in preset.facilities}
        medicine_ids = {m.id for m in preset.medicines}
        if params.surge_facility_id is not None and params.surge_facility_id not in facility_ids:
            raise InvalidActionError(f"Unknown surge_facility_id: {params.surge_facility_id}")
        if params.surge_medicine_id is not None and params.surge_medicine_id not in medicine_ids:
            raise InvalidActionError(f"Unknown surge_medicine_id: {params.surge_medicine_id}")
        for route_key in params.disrupted_routes:
            ends = route_key.split("->", 1)
            if any(end not in facility_ids for end in ends):
                raise InvalidActionError(f"Unknown route in disrupted_routes: {route_key}")

    def _log(self, message: str) -> None:
        stamp = datetime.now(UTC).strftime("%H:%M:%S UTC")
        self._action_log.appendleft(f"[{stamp}] {message}")

    def _find_transfer(self, proposal_id: str) -> TransferProposal:
        current = self.get_current_analysis()
        target = next((p for p in current.transfer_proposals if p.id == proposal_id), None)
        if target is None:
            raise UnknownEntityError(f"Transfer proposal {proposal_id} not found")
        return target

    @staticmethod
    def _require_not_rejected(target: TransferProposal, verb: str) -> None:
        if target.status == "rejected":
            raise InvalidActionError(f"Cannot {verb} {target.id}: it was rejected.")

    def _update_quantity(self, target: TransferProposal, quantity: int | None) -> None:
        self._require_not_rejected(target, "edit")
        if quantity is None or not 1 <= quantity <= target.max_quantity:
            raise InvalidActionError(
                f"Quantity for {target.id} must be between 1 and {target.max_quantity} "
                "(limited by batch stock, donor safety floor and recipient shelf-life capacity)."
            )
        self._transfer_qty[target.id] = quantity
        self._log(f"Updated {target.id} quantity to {quantity} units.")

    def _execute_transfer(self, target: TransferProposal) -> None:
        """Move units between simulated batch inventories (dispatch simulation)."""
        self._require_not_rejected(target, "execute")
        source = next(
            (b for b in self._batches if b.batch_id == target.batch_id and b.facility_id == target.from_facility_id),
            None,
        )
        qty = target.quantity
        if source is None or source.quantity < qty:
            raise InvalidActionError(f"Insufficient stock in batch {target.batch_id} to execute {target.id}.")
        source.quantity -= qty

        dest_id = f"{target.batch_id}@{target.to_facility_id}"
        dest = next((b for b in self._batches if b.batch_id == dest_id), None)
        if dest is not None:
            dest.quantity += qty
        else:
            self._batches.append(
                Batch(
                    batch_id=dest_id,
                    facility_id=target.to_facility_id,
                    medicine_id=target.medicine_id,
                    quantity=qty,
                    days_until_expiry=max(1, round(source.days_until_expiry - target.transit_days)),
                )
            )
        self._transfer_status.pop(target.id, None)
        self._transfer_qty.pop(target.id, None)
        self._log(
            f"Executed {target.id}: moved {qty} x {target.medicine_name} from "
            f"{target.from_facility_name} to {target.to_facility_name}."
        )

    # ------------------------------------------------------------------ #
    # Pipeline
    # ------------------------------------------------------------------ #
    def _run(self) -> NetworkAnalysisResponse:
        preset = self._presets[self._active_preset_id]
        params = self._params

        forecasts = build_stock_forecasts(preset.facilities, preset.medicines, self._batches, preset.histories, params)
        expiry_risks, unconsumable = analyze_batch_expiry(
            preset.facilities, preset.medicines, self._batches, forecasts, params
        )
        proposals = [
            self._apply_transfer_overrides(p)
            for p in generate_redistribution_proposals(
                preset.facilities, preset.medicines, self._batches, preset.routes, forecasts, unconsumable, params
            )
        ]
        procurements = [
            po.model_copy(update={"status": self._procurement_status[po.id]})
            if po.id in self._procurement_status
            else po
            for po in generate_procurement_recommendations(
                preset.facilities, preset.medicines, forecasts, expiry_risks, proposals, params
            )
        ]
        kpis = compute_kpis(forecasts, expiry_risks, proposals, procurements)
        self._last_analysis = NetworkAnalysisResponse(
            preset_id=preset.id,
            preset_name=preset.name,
            simulation_params=params,
            kpis=kpis,
            facilities=build_facility_summaries(preset, forecasts, expiry_risks),
            routes=preset.routes,
            medicines=preset.medicines,
            batches=[b.model_copy() for b in self._batches],
            forecasts=forecasts,
            expiry_risks=expiry_risks,
            transfer_proposals=proposals,
            procurement_recommendations=procurements,
            executive_brief=build_executive_brief(preset, kpis, forecasts, expiry_risks, proposals, procurements),
            transfer_action_log=list(self._action_log),
        )
        return self._last_analysis

    def _apply_transfer_overrides(self, proposal: TransferProposal) -> TransferProposal:
        if proposal.id in self._transfer_qty:
            proposal = _with_quantity(proposal, self._transfer_qty[proposal.id])
        if proposal.id in self._transfer_status:
            proposal = proposal.model_copy(update={"status": self._transfer_status[proposal.id]})
        return proposal


# ---------------------------------------------------------------------- #
# Pure aggregation helpers
# ---------------------------------------------------------------------- #
def compute_kpis(
    forecasts: list[StockForecast],
    expiry_risks: list[ExpiryRiskItem],
    proposals: list[TransferProposal],
    procurements: list[ProcurementRecommendation],
) -> NetworkKPIs:
    """Network-level indicators shown in the KPI strip."""
    critical = sum(1 for f in forecasts if f.risk_level == "critical")
    high = sum(1 for f in forecasts if f.risk_level == "high")
    active = [p for p in proposals if p.status != "rejected"]
    covered_pairs = {(p.to_facility_id, p.medicine_id) for p in active}
    active_pos = [po for po in procurements if po.status != "rejected"]

    unresolved = sum(
        1
        for f in forecasts
        if f.risk_level in ("critical", "high") and (f.facility_id, f.medicine_id) not in covered_pairs
    )
    total_pairs = max(1, len(forecasts))
    resilience = round(max(15.0, min(99.5, 100.0 - (unresolved / total_pairs) * 140.0 - critical * 2.5)), 1)

    return NetworkKPIs(
        critical_stockout_risks=critical,
        high_stockout_risks=high,
        total_units_at_expiry_risk=sum(e.unconsumable_surplus_units for e in expiry_risks),
        total_waste_value_at_risk=round(sum(e.waste_value_at_risk for e in expiry_risks), 2),
        proposed_transfer_units=sum(p.quantity for p in active),
        expiry_units_rescued_by_transfers=sum(p.expiry_units_rescued for p in active),
        stockout_alerts_resolved_by_transfers=len(covered_pairs),
        recommended_procurement_units=sum(po.recommended_order_qty for po in active_pos),
        recommended_procurement_cost=round(sum(po.estimated_cost for po in active_pos), 2),
        network_resilience_score=resilience,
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
        critical = risks.count("critical")
        high = risks.count("high")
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
    critical = sorted((f for f in forecasts if f.risk_level == "critical"), key=lambda f: f.days_of_stock)
    if critical:
        top = critical[0]
        brief.append(
            f"Stockout alert: {top.facility_name} has {top.days_of_stock:.1f} days of {top.medicine_name} left "
            f"({top.on_hand_units} units) against a {top.lead_time_days}-day supplier lead time."
        )
    if proposals:
        brief.append(
            f"Redistribution: {len(proposals)} transfer proposals move {kpis.proposed_transfer_units} units, "
            f"covering {kpis.stockout_alerts_resolved_by_transfers} shortage points and rescuing "
            f"{kpis.expiry_units_rescued_by_transfers} units that would otherwise expire."
        )
    worst_expiry = max(expiry_risks, key=lambda e: e.unconsumable_surplus_units, default=None)
    if worst_expiry is not None and worst_expiry.unconsumable_surplus_units > 0:
        brief.append(
            f"Expiry watch: batch {worst_expiry.batch_id} at {worst_expiry.facility_name} "
            f"({worst_expiry.medicine_name}) has {worst_expiry.unconsumable_surplus_units} units local demand "
            f"cannot use before it expires in {worst_expiry.days_until_expiry} days."
        )
    emergency = sum(1 for p in procurements if p.urgency == "emergency")
    if emergency:
        brief.append(
            f"Procurement: {emergency} emergency purchase order(s) needed where network surplus cannot cover "
            "lead-time demand."
        )
    if not brief:
        brief.append(f"{preset.name} is balanced: no critical stockout or wastage alerts.")
    return brief

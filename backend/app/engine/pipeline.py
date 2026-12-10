"""Stateful orchestrator that chains the engine stages and applies human decisions.

Stages: forecast demand -> FEFO expiry simulation -> constrained redistribution
-> net-aware procurement -> KPIs + executive brief.

All public methods are guarded by a re-entrant lock because FastAPI executes
sync endpoints concurrently in a thread pool.
"""

from __future__ import annotations

import threading
from collections.abc import Mapping

from app.data_presets import DEFAULT_PRESET_ID, ScenarioPreset, get_all_presets, list_preset_info
from app.engine.common import InvalidActionError, UnknownEntityError
from app.engine.decisions import DecisionStore
from app.engine.expiry import analyze_batch_expiry
from app.engine.forecasting import build_stock_forecasts
from app.engine.inventory import dispatch_transfer
from app.engine.procurement import generate_procurement_recommendations
from app.engine.redistribution import generate_redistribution_proposals
from app.engine.reporting import build_executive_brief, build_facility_summaries, compute_kpis
from app.models import (
    Batch,
    NetworkAnalysisResponse,
    PresetInfo,
    ProcurementAction,
    ProcurementRecommendation,
    ProcurementStatus,
    SimulationParams,
    TransferAction,
    TransferProposal,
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
        self._decisions = DecisionStore()
        self._last_analysis: NetworkAnalysisResponse | None = None
        self._load_preset(default_preset_id)

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    def list_presets(self) -> list[PresetInfo]:
        return list_preset_info()

    @property
    def batches(self) -> list[Batch]:
        """Snapshot of the live (simulated) batch inventory."""
        with self._lock:
            return [b.model_copy() for b in self._batches]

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
            if action != "reject" and target.status == "rejected":
                raise InvalidActionError(f"Cannot {action.replace('_', ' ')} {target.id}: it was rejected.")
            if action == "update_qty":
                self._update_quantity(target, quantity)
            elif action == "approve":
                self._decisions.set_transfer_status(target.id, "approved")
                self._decisions.record(
                    f"Approved {target.id}: {target.quantity} x {target.medicine_name} "
                    f"({target.from_facility_name} -> {target.to_facility_name})."
                )
            elif action == "reject":
                self._decisions.set_transfer_status(target.id, "rejected")
                self._decisions.record(f"Rejected {target.id} ({target.medicine_name}).")
            else:  # execute
                dispatch_transfer(self._batches, target)
                self._decisions.forget_transfer(target.id)
                self._decisions.record(
                    f"Executed {target.id}: moved {target.quantity} x {target.medicine_name} from "
                    f"{target.from_facility_name} to {target.to_facility_name}."
                )
            return self._run()

    def apply_procurement_action(self, rec_id: str, action: ProcurementAction) -> NetworkAnalysisResponse:
        with self._lock:
            target = self._find_procurement(rec_id)
            status: ProcurementStatus = "approved" if action == "approve" else "rejected"
            self._decisions.set_procurement_status(rec_id, status)
            self._decisions.record(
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
        self._batches = [b.model_copy() for b in self._presets[preset_id].batches]
        self._decisions.clear()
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
            if any(end not in facility_ids for end in route_key.split("->", 1)):
                raise InvalidActionError(f"Unknown route in disrupted_routes: {route_key}")

    def _find_transfer(self, proposal_id: str) -> TransferProposal:
        found = next((p for p in self.get_current_analysis().transfer_proposals if p.id == proposal_id), None)
        if found is None:
            raise UnknownEntityError(f"Transfer proposal {proposal_id} not found")
        return found

    def _find_procurement(self, rec_id: str) -> ProcurementRecommendation:
        found = next((r for r in self.get_current_analysis().procurement_recommendations if r.id == rec_id), None)
        if found is None:
            raise UnknownEntityError(f"Procurement recommendation {rec_id} not found")
        return found

    def _update_quantity(self, target: TransferProposal, quantity: int | None) -> None:
        if quantity is None or not 1 <= quantity <= target.max_quantity:
            raise InvalidActionError(
                f"Quantity for {target.id} must be between 1 and {target.max_quantity} "
                "(limited by batch stock, donor safety floor and recipient shelf-life capacity)."
            )
        self._decisions.set_transfer_quantity(target.id, quantity)
        self._decisions.record(f"Updated {target.id} quantity to {quantity} units.")

    # ------------------------------------------------------------------ #
    # Pipeline
    # ------------------------------------------------------------------ #
    def _run(self) -> NetworkAnalysisResponse:
        preset = self._presets[self._active_preset_id]
        params = self._params
        facilities, medicines = preset.facilities, preset.medicines

        forecasts = build_stock_forecasts(facilities, medicines, self._batches, preset.histories, params)
        expiry_risks, unconsumable = analyze_batch_expiry(facilities, medicines, self._batches, forecasts, params)
        proposals = [
            self._decisions.apply_to_transfer(p)
            for p in generate_redistribution_proposals(
                facilities, medicines, self._batches, preset.routes, forecasts, unconsumable, params
            )
        ]
        procurements = [
            self._decisions.apply_to_procurement(po)
            for po in generate_procurement_recommendations(
                facilities, medicines, forecasts, expiry_risks, proposals, params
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
            medicines=medicines,
            batches=[b.model_copy() for b in self._batches],
            forecasts=forecasts,
            expiry_risks=expiry_risks,
            transfer_proposals=proposals,
            procurement_recommendations=procurements,
            executive_brief=build_executive_brief(preset, kpis, forecasts, expiry_risks, proposals, procurements),
            transfer_action_log=self._decisions.audit_log,
        )
        return self._last_analysis

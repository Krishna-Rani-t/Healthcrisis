"""Pydantic domain and API models.

All inbound payloads use ``extra="forbid"`` plus tight length / pattern limits so
malformed or oversized input is rejected at the boundary with a 422.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

# --------------------------------------------------------------------------- #
# Shared constrained types
# --------------------------------------------------------------------------- #
ENTITY_ID_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,63}$"
TRANSFER_ID_PATTERN = r"^TRF-[0-9A-F]{8}$"
PROCUREMENT_ID_PATTERN = r"^PO-[0-9A-F]{8}$"

EntityId = Annotated[str, StringConstraints(pattern=ENTITY_ID_PATTERN, max_length=64)]
RouteKey = Annotated[
    str,
    StringConstraints(
        pattern=r"^[a-z0-9][a-z0-9_-]{0,63}->[a-z0-9][a-z0-9_-]{0,63}$",
        max_length=130,
    ),
]

FacilityType = Literal["Central Hospital", "District Hospital", "Rural Clinic", "Cold-Chain Hub"]
Criticality = Literal["critical", "high", "standard"]
RiskLevel = Literal["critical", "high", "moderate", "healthy", "surplus"]
ProposalStatus = Literal["pending", "approved", "rejected"]
ProcurementStatus = Literal["pending", "approved", "rejected"]
ProcurementUrgency = Literal["emergency", "scheduled", "monitor"]
ExpirySeverity = Literal["immediate", "warning", "watch"]
TransferAction = Literal["approve", "reject", "execute", "update_qty"]
ProcurementAction = Literal["approve", "reject"]
AssistantRole = Literal["facility_pharmacist", "network_coordinator", "procurement_officer"]


class _Strict(BaseModel):
    """Base for request models: unknown fields are rejected."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# --------------------------------------------------------------------------- #
# Network master data
# --------------------------------------------------------------------------- #
class Facility(BaseModel):
    id: str
    name: str
    facility_type: FacilityType
    region: str
    x: float = Field(..., ge=0, le=100, description="Normalised map x-coordinate (0-100)")
    y: float = Field(..., ge=0, le=100, description="Normalised map y-coordinate (0-100)")
    has_cold_chain: bool = True
    lead_time_days: int = Field(7, ge=1)


class Route(BaseModel):
    from_facility_id: str
    to_facility_id: str
    distance_km: float = Field(..., gt=0)
    transit_days: float = Field(..., gt=0)
    cold_chain_capable: bool = True


class Medicine(BaseModel):
    id: str
    name: str
    category: str
    unit: str = "units"
    cold_chain_required: bool = False
    criticality: Criticality = "high"
    unit_cost: float = Field(12.0, ge=0)
    min_usable_shelf_life_days: int = Field(5, ge=0)


class Batch(BaseModel):
    batch_id: str
    facility_id: str
    medicine_id: str
    quantity: int = Field(..., ge=0)
    days_until_expiry: int = Field(..., ge=0)


class ConsumptionHistory(BaseModel):
    facility_id: str
    medicine_id: str
    daily_usage: list[float]


class PresetInfo(BaseModel):
    id: str
    name: str
    description: str


# --------------------------------------------------------------------------- #
# Simulation input
# --------------------------------------------------------------------------- #
class SimulationParams(_Strict):
    """What-if levers. Every field is bounded to keep the engine numerically sane."""

    preset_id: EntityId = "regional_network"
    demand_surge_multiplier: float = Field(1.0, ge=0.5, le=3.5)
    surge_facility_id: EntityId | None = None
    surge_medicine_id: EntityId | None = None
    lead_time_delay_days: int = Field(0, ge=0, le=21)
    disrupted_routes: list[RouteKey] = Field(default_factory=list, max_length=50)
    safety_days: int = Field(5, ge=1, le=20)
    planning_horizon_days: int = Field(21, ge=7, le=60)
    expiry_threshold_days: int = Field(30, ge=5, le=90)


# --------------------------------------------------------------------------- #
# Engine outputs
# --------------------------------------------------------------------------- #
class DecisionExplanation(BaseModel):
    headline: str
    why_summary: str
    causal_factors: list[str]
    recommended_action: str
    expected_impact: str
    confidence_score: float = Field(..., ge=0.0, le=1.0)


class StockForecast(BaseModel):
    facility_id: str
    facility_name: str
    medicine_id: str
    medicine_name: str
    on_hand_units: int
    expiring_soon_units: int
    avg_daily_demand: float
    forecast_daily_demand: float
    demand_std: float
    trend_pct: float
    surge_detected: bool
    days_of_stock: float
    lead_time_days: int
    safety_stock_units: int
    reorder_point_units: int
    risk_level: RiskLevel
    predicted_stockout_day: int | None
    forecast_method: str = "holt-damped"
    forecast_mape_pct: float = 0.0
    historical_series: list[float]
    projected_series: list[float]
    explanation: DecisionExplanation


class ExpiryRiskItem(BaseModel):
    batch_id: str
    facility_id: str
    facility_name: str
    medicine_id: str
    medicine_name: str
    quantity: int
    days_until_expiry: int
    projected_local_consumption_before_expiry: float
    unconsumable_surplus_units: int
    waste_value_at_risk: float
    severity: ExpirySeverity
    recommended_action: str


class TransferConstraintCheck(BaseModel):
    cold_chain_ok: bool
    donor_buffer_ok: bool
    arrives_before_stockout: bool
    post_transit_shelf_life_ok: bool
    route_available: bool
    notes: list[str]


class TransferProposal(BaseModel):
    id: str
    from_facility_id: str
    from_facility_name: str
    to_facility_id: str
    to_facility_name: str
    medicine_id: str
    medicine_name: str
    batch_id: str
    quantity: int
    max_quantity: int
    distance_km: float
    transit_days: float
    donor_days_of_stock_before: float
    donor_days_of_stock_after: float
    recipient_days_of_stock_before: float
    recipient_days_of_stock_after: float
    expiry_units_rescued: int
    stockout_days_prevented: float
    priority_score: float
    status: ProposalStatus = "pending"
    constraints: TransferConstraintCheck
    explanation: DecisionExplanation


class ProcurementRecommendation(BaseModel):
    id: str
    facility_id: str
    facility_name: str
    medicine_id: str
    medicine_name: str
    current_on_hand: int
    inbound_transfer_units: int
    outbound_transfer_units: int
    expiring_unusable_units: int
    lead_time_days: int
    recommended_order_qty: int
    estimated_cost: float
    urgency: ProcurementUrgency
    order_by_day: int
    status: ProcurementStatus = "pending"
    explanation: DecisionExplanation


class NetworkKPIs(BaseModel):
    critical_stockout_risks: int
    high_stockout_risks: int
    total_units_at_expiry_risk: int
    total_waste_value_at_risk: float
    proposed_transfer_units: int
    expiry_units_rescued_by_transfers: int
    stockout_alerts_resolved_by_transfers: int
    recommended_procurement_units: int
    recommended_procurement_cost: float
    network_resilience_score: float


class FacilityHealthSummary(BaseModel):
    facility_id: str
    facility_name: str
    facility_type: FacilityType
    region: str
    x: float
    y: float
    has_cold_chain: bool
    lead_time_days: int
    critical_count: int
    high_risk_count: int
    surplus_count: int
    expiring_units: int
    overall_status: Literal["critical", "warning", "healthy"]


class NetworkAnalysisResponse(BaseModel):
    preset_id: str
    preset_name: str
    simulation_params: SimulationParams
    kpis: NetworkKPIs
    facilities: list[FacilityHealthSummary]
    routes: list[Route]
    medicines: list[Medicine]
    batches: list[Batch]
    forecasts: list[StockForecast]
    expiry_risks: list[ExpiryRiskItem]
    transfer_proposals: list[TransferProposal]
    procurement_recommendations: list[ProcurementRecommendation]
    executive_brief: list[str]
    transfer_action_log: list[str] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
# Action / copilot requests
# --------------------------------------------------------------------------- #
class TransferActionRequest(_Strict):
    action: TransferAction
    quantity: int | None = Field(None, ge=1, le=100_000)

    @model_validator(mode="after")
    def _quantity_required_for_update(self) -> TransferActionRequest:
        if self.action == "update_qty" and self.quantity is None:
            raise ValueError("quantity is required when action is 'update_qty'")
        return self


class ProcurementActionRequest(_Strict):
    action: ProcurementAction


class AssistantContext(_Strict):
    """Who is asking: the assistant tailors priorities to this persona and facility."""

    role: AssistantRole = "network_coordinator"
    facility_id: EntityId | None = None


class CopilotRequest(_Strict):
    question: str = Field(..., min_length=3, max_length=500)
    context: AssistantContext = Field(default_factory=AssistantContext)


class CopilotResponse(BaseModel):
    answer: str
    source: Literal["gemini", "rules"]
    model: str | None = None
    grounded_on: list[str] = Field(default_factory=list)
    context_label: str = ""


class HealthResponse(BaseModel):
    status: Literal["ok"]
    version: str
    copilot_backend: Literal["gemini", "rules"]
    approval_auth_required: bool

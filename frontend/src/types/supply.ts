/** Types mirroring the FastAPI response models in backend/app/models.py. */

export type FacilityType = "Central Hospital" | "District Hospital" | "Rural Clinic" | "Cold-Chain Hub";
export type Criticality = "critical" | "high" | "standard";
export type RiskLevel = "critical" | "high" | "moderate" | "healthy" | "surplus";
export type ProposalStatus = "pending" | "approved" | "rejected";
export type ProcurementStatus = "pending" | "approved" | "rejected";
export type ProcurementUrgency = "emergency" | "scheduled" | "monitor";
export type ExpirySeverity = "immediate" | "warning" | "watch";
export type TransferAction = "approve" | "reject" | "execute" | "update_qty";
export type ProcurementAction = "approve" | "reject";
export type AssistantRole = "facility_pharmacist" | "network_coordinator" | "procurement_officer";

export interface AssistantContext {
  role: AssistantRole;
  facility_id: string | null;
}

export interface PresetInfo {
  id: string;
  name: string;
  description: string;
}

export interface Route {
  from_facility_id: string;
  to_facility_id: string;
  distance_km: number;
  transit_days: number;
  cold_chain_capable: boolean;
}

export interface Medicine {
  id: string;
  name: string;
  category: string;
  unit: string;
  cold_chain_required: boolean;
  criticality: Criticality;
  unit_cost: number;
  min_usable_shelf_life_days: number;
}

export interface Batch {
  batch_id: string;
  facility_id: string;
  medicine_id: string;
  quantity: number;
  days_until_expiry: number;
}

export interface SimulationParams {
  preset_id: string;
  demand_surge_multiplier: number;
  surge_facility_id: string | null;
  surge_medicine_id: string | null;
  lead_time_delay_days: number;
  disrupted_routes: string[];
  safety_days: number;
  planning_horizon_days: number;
  expiry_threshold_days: number;
}

export interface DecisionExplanation {
  headline: string;
  why_summary: string;
  causal_factors: string[];
  recommended_action: string;
  expected_impact: string;
  confidence_score: number;
}

export interface StockForecast {
  facility_id: string;
  facility_name: string;
  medicine_id: string;
  medicine_name: string;
  on_hand_units: number;
  expiring_soon_units: number;
  avg_daily_demand: number;
  forecast_daily_demand: number;
  demand_std: number;
  trend_pct: number;
  surge_detected: boolean;
  days_of_stock: number;
  lead_time_days: number;
  safety_stock_units: number;
  reorder_point_units: number;
  risk_level: RiskLevel;
  predicted_stockout_day: number | null;
  forecast_method: string;
  forecast_mape_pct: number;
  historical_series: number[];
  projected_series: number[];
  explanation: DecisionExplanation;
}

export interface ExpiryRiskItem {
  batch_id: string;
  facility_id: string;
  facility_name: string;
  medicine_id: string;
  medicine_name: string;
  quantity: number;
  days_until_expiry: number;
  projected_local_consumption_before_expiry: number;
  unconsumable_surplus_units: number;
  waste_value_at_risk: number;
  severity: ExpirySeverity;
  recommended_action: string;
}

export interface TransferConstraintCheck {
  cold_chain_ok: boolean;
  donor_buffer_ok: boolean;
  arrives_before_stockout: boolean;
  post_transit_shelf_life_ok: boolean;
  route_available: boolean;
  notes: string[];
}

export interface TransferProposal {
  id: string;
  from_facility_id: string;
  from_facility_name: string;
  to_facility_id: string;
  to_facility_name: string;
  medicine_id: string;
  medicine_name: string;
  batch_id: string;
  quantity: number;
  max_quantity: number;
  distance_km: number;
  transit_days: number;
  donor_days_of_stock_before: number;
  donor_days_of_stock_after: number;
  recipient_days_of_stock_before: number;
  recipient_days_of_stock_after: number;
  expiry_units_rescued: number;
  stockout_days_prevented: number;
  priority_score: number;
  status: ProposalStatus;
  constraints: TransferConstraintCheck;
  explanation: DecisionExplanation;
}

export interface ProcurementRecommendation {
  id: string;
  facility_id: string;
  facility_name: string;
  medicine_id: string;
  medicine_name: string;
  current_on_hand: number;
  inbound_transfer_units: number;
  outbound_transfer_units: number;
  expiring_unusable_units: number;
  lead_time_days: number;
  recommended_order_qty: number;
  estimated_cost: number;
  urgency: ProcurementUrgency;
  order_by_day: number;
  status: ProcurementStatus;
  explanation: DecisionExplanation;
}

export interface NetworkKPIs {
  critical_stockout_risks: number;
  high_stockout_risks: number;
  total_units_at_expiry_risk: number;
  total_waste_value_at_risk: number;
  proposed_transfer_units: number;
  expiry_units_rescued_by_transfers: number;
  stockout_alerts_resolved_by_transfers: number;
  recommended_procurement_units: number;
  recommended_procurement_cost: number;
  network_resilience_score: number;
}

export interface FacilityHealthSummary {
  facility_id: string;
  facility_name: string;
  facility_type: FacilityType;
  region: string;
  x: number;
  y: number;
  has_cold_chain: boolean;
  lead_time_days: number;
  critical_count: number;
  high_risk_count: number;
  surplus_count: number;
  expiring_units: number;
  overall_status: "critical" | "warning" | "healthy";
}

export interface NetworkAnalysisResponse {
  preset_id: string;
  preset_name: string;
  simulation_params: SimulationParams;
  kpis: NetworkKPIs;
  facilities: FacilityHealthSummary[];
  routes: Route[];
  medicines: Medicine[];
  batches: Batch[];
  forecasts: StockForecast[];
  expiry_risks: ExpiryRiskItem[];
  transfer_proposals: TransferProposal[];
  procurement_recommendations: ProcurementRecommendation[];
  executive_brief: string[];
  transfer_action_log: string[];
}

export interface HealthInfo {
  status: "ok";
  version: string;
  copilot_backend: "gemini" | "rules";
  approval_auth_required: boolean;
}

export interface CopilotAnswer {
  answer: string;
  source: "gemini" | "rules";
  model: string | null;
  grounded_on: string[];
  context_label: string;
}

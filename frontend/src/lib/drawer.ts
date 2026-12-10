import type {
  DecisionExplanation,
  ProcurementRecommendation,
  StockForecast,
  TransferProposal,
} from "../types/supply";
import { RISK_LABEL } from "./format";

/** Content shown in the AI decision drawer for any explained record. */
export interface DrawerContent {
  title: string;
  subtitle: string;
  explanation: DecisionExplanation;
  forecast?: StockForecast | null;
}

export function forecastDrawer(fc: StockForecast): DrawerContent {
  return {
    title: `${fc.facility_name} — ${fc.medicine_name}`,
    subtitle: `${RISK_LABEL[fc.risk_level]} · ${fc.on_hand_units} units on hand`,
    explanation: fc.explanation,
    forecast: fc,
  };
}

export function transferDrawer(p: TransferProposal): DrawerContent {
  return {
    title: `Transfer proposal ${p.id}`,
    subtitle: `${p.from_facility_name} → ${p.to_facility_name} (${p.medicine_name})`,
    explanation: p.explanation,
  };
}

export function procurementDrawer(po: ProcurementRecommendation): DrawerContent {
  return {
    title: `Purchase recommendation ${po.id}`,
    subtitle: `${po.facility_name} — ${po.medicine_name}`,
    explanation: po.explanation,
  };
}

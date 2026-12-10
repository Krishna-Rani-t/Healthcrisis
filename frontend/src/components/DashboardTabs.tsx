import { ArrowRightLeft, Clock, LayoutGrid, ShoppingCart } from "lucide-react";
import { Suspense, lazy, useMemo, useState } from "react";
import { panelId, tabId } from "../lib/ids";
import type {
  NetworkAnalysisResponse,
  ProcurementAction,
  ProcurementRecommendation,
  StockForecast,
  TransferAction,
  TransferProposal,
} from "../types/supply";
import { InventoryMatrix } from "./InventoryMatrix";
import { NetworkMap } from "./NetworkMap";
import { Tabs, type TabDefinition } from "./Tabs";

// Secondary views are code-split so the first paint only ships the overview.
const RedistributionBoard = lazy(() => import("./RedistributionBoard"));
const ExpiryWatchlist = lazy(() => import("./ExpiryWatchlist"));
const ProcurementTable = lazy(() => import("./ProcurementTable"));

type TabKey = "overview" | "redistribution" | "expiry" | "procurement";

interface DashboardTabsProps {
  data: NetworkAnalysisResponse;
  busy: boolean;
  onTransferAction: (id: string, action: TransferAction, quantity?: number) => void;
  onProcurementAction: (id: string, action: ProcurementAction) => void;
  onInspectForecast: (forecast: StockForecast) => void;
  onInspectTransfer: (proposal: TransferProposal) => void;
  onInspectProcurement: (rec: ProcurementRecommendation) => void;
}

/** The four analysis views behind an accessible tab list. */
export function DashboardTabs({
  data,
  busy,
  onTransferAction,
  onProcurementAction,
  onInspectForecast,
  onInspectTransfer,
  onInspectProcurement,
}: DashboardTabsProps) {
  const [activeTab, setActiveTab] = useState<TabKey>("overview");
  const [selectedFacilityId, setSelectedFacilityId] = useState<string | null>(null);
  // A facility filter from another scenario would hide every column: ignore it.
  const facilityFilter = data.facilities.some((f) => f.facility_id === selectedFacilityId)
    ? selectedFacilityId
    : null;

  const tabs = useMemo<TabDefinition<TabKey>[]>(
    () => [
      { id: "overview", label: "Network & inventory", icon: <LayoutGrid size={15} /> },
      {
        id: "redistribution",
        label: "Smart redistribution",
        icon: <ArrowRightLeft size={15} />,
        count: data.transfer_proposals.length,
      },
      {
        id: "expiry",
        label: "Expiry watch",
        icon: <Clock size={15} />,
        count: data.expiry_risks.filter((e) => e.unconsumable_surplus_units > 0).length,
      },
      {
        id: "procurement",
        label: "Procurement plan",
        icon: <ShoppingCart size={15} />,
        count: data.procurement_recommendations.length,
      },
    ],
    [data],
  );

  return (
    <>
      <Tabs tabs={tabs} active={activeTab} onChange={setActiveTab} label="Supply intelligence views" />
      <div role="tabpanel" id={panelId(activeTab)} aria-labelledby={tabId(activeTab)}>
        <Suspense fallback={<div className="card loading-card">Loading view…</div>}>
          {activeTab === "overview" && (
            <div className="split-grid">
              <NetworkMap
                facilities={data.facilities}
                routes={data.routes}
                proposals={data.transfer_proposals}
                disruptedRoutes={data.simulation_params.disrupted_routes}
                selectedFacilityId={facilityFilter}
                onSelectFacility={setSelectedFacilityId}
              />
              <InventoryMatrix
                facilities={data.facilities}
                medicines={data.medicines}
                forecasts={data.forecasts}
                selectedFacilityId={facilityFilter}
                onSelectForecast={onInspectForecast}
              />
            </div>
          )}
          {activeTab === "redistribution" && (
            <RedistributionBoard
              proposals={data.transfer_proposals}
              actionLog={data.transfer_action_log}
              busy={busy}
              onAction={onTransferAction}
              onInspect={onInspectTransfer}
            />
          )}
          {activeTab === "expiry" && <ExpiryWatchlist items={data.expiry_risks} />}
          {activeTab === "procurement" && (
            <ProcurementTable
              recommendations={data.procurement_recommendations}
              busy={busy}
              onAction={onProcurementAction}
              onInspect={onInspectProcurement}
            />
          )}
        </Suspense>
      </div>
    </>
  );
}

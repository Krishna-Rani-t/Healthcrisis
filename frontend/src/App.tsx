import { X } from "lucide-react";
import { Suspense, lazy, useCallback, useState } from "react";
import { AppHeader } from "./components/AppHeader";
import { CopilotPanel } from "./components/CopilotPanel";
import { DashboardTabs } from "./components/DashboardTabs";
import { ExecutiveBrief } from "./components/ExecutiveBrief";
import { KpiStrip } from "./components/KpiStrip";
import { SimulatorPanel } from "./components/SimulatorPanel";
import { useSupplyAnalysis } from "./hooks/useSupplyAnalysis";
import { forecastDrawer, procurementDrawer, transferDrawer, type DrawerContent } from "./lib/drawer";
import type { ProcurementRecommendation, StockForecast, TransferProposal } from "./types/supply";

const DecisionDrawer = lazy(() => import("./components/DecisionDrawer"));
const SIMULATOR_ID = "simulator-panel";

/** Page shell: header, live status, KPIs, assistant and the analysis views. */
export function App() {
  const state = useSupplyAnalysis();
  const { data, presets, health, busy, error } = state;
  const [showSimulator, setShowSimulator] = useState(false);
  const [drawer, setDrawer] = useState<DrawerContent | null>(null);

  const openForecast = useCallback((fc: StockForecast) => setDrawer(forecastDrawer(fc)), []);
  const openTransfer = useCallback((p: TransferProposal) => setDrawer(transferDrawer(p)), []);
  const openProcurement = useCallback(
    (po: ProcurementRecommendation) => setDrawer(procurementDrawer(po)),
    [],
  );
  const closeDrawer = useCallback(() => setDrawer(null), []);

  return (
    <>
      <a className="skip-link" href="#main">
        Skip to main content
      </a>
      <AppHeader
        presets={presets}
        activePresetId={data?.preset_id ?? null}
        busy={busy}
        simulatorOpen={showSimulator}
        simulatorId={SIMULATOR_ID}
        approvalAuthRequired={health?.approval_auth_required ?? false}
        onSwitchPreset={state.switchPreset}
        onToggleSimulator={() => setShowSimulator((open) => !open)}
        onReset={state.reset}
        onApproverKey={state.setApproverKey}
      />

      <main id="main" className="container" tabIndex={-1} aria-busy={busy}>
        <div className="sr-only" role="status" aria-live="polite">
          {busy ? "Updating analysis…" : state.announcement}
        </div>

        {error && (
          <div className="alert" role="alert">
            <span>{error}</span>
            <button
              type="button"
              className="btn btn-danger-outline btn-sm btn-icon"
              onClick={state.dismissError}
              aria-label="Dismiss error"
            >
              <X size={14} />
            </button>
          </div>
        )}

        {!data ? (
          <div className="card loading-card">
            {error ? "Unable to load data." : "Loading supply intelligence…"}
          </div>
        ) : (
          <>
            {showSimulator && (
              <SimulatorPanel
                key={`${data.preset_id}-${state.scenarioVersion}`}
                id={SIMULATOR_ID}
                initialParams={data.simulation_params}
                facilities={data.facilities}
                medicines={data.medicines}
                routes={data.routes}
                busy={busy}
                onChange={state.simulate}
                onReset={state.reset}
              />
            )}

            <KpiStrip kpis={data.kpis} />

            <div className="insight-grid">
              <ExecutiveBrief items={data.executive_brief} />
              <CopilotPanel
                backend={health?.copilot_backend}
                facilities={data.facilities}
                contextKey={`${data.preset_id}:${data.executive_brief.join("|")}:${data.transfer_action_log.length}`}
              />
            </div>

            <DashboardTabs
              data={data}
              busy={busy}
              onTransferAction={state.transferAction}
              onProcurementAction={state.procurementAction}
              onInspectForecast={openForecast}
              onInspectTransfer={openTransfer}
              onInspectProcurement={openProcurement}
            />
          </>
        )}
      </main>

      {drawer && (
        <Suspense fallback={null}>
          <DecisionDrawer {...drawer} onClose={closeDrawer} />
        </Suspense>
      )}
    </>
  );
}

export default App;

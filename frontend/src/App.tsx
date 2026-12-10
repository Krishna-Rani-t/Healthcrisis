import {
  ArrowRightLeft,
  Clock,
  Download,
  KeyRound,
  LayoutGrid,
  RefreshCw,
  ShieldAlert,
  ShoppingCart,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { Suspense, lazy, useCallback, useMemo, useState, type FormEvent } from "react";
import { api } from "./api/client";
import { CopilotPanel } from "./components/CopilotPanel";
import { ExecutiveBrief } from "./components/ExecutiveBrief";
import { InventoryMatrix } from "./components/InventoryMatrix";
import { KpiStrip } from "./components/KpiStrip";
import { NetworkMap } from "./components/NetworkMap";
import { SimulatorPanel } from "./components/SimulatorPanel";
import { Tabs, type TabDefinition } from "./components/Tabs";
import { panelId, tabId } from "./lib/ids";
import { useSupplyAnalysis } from "./hooks/useSupplyAnalysis";
import { RISK_LABEL } from "./lib/format";
import type {
  DecisionExplanation,
  ProcurementRecommendation,
  StockForecast,
  TransferProposal,
} from "./types/supply";

// Secondary views are code-split so the first paint only ships the overview.
const RedistributionBoard = lazy(() => import("./components/RedistributionBoard"));
const ExpiryWatchlist = lazy(() => import("./components/ExpiryWatchlist"));
const ProcurementTable = lazy(() => import("./components/ProcurementTable"));
const DecisionDrawer = lazy(() => import("./components/DecisionDrawer"));

type TabKey = "overview" | "redistribution" | "expiry" | "procurement";

interface DrawerState {
  title: string;
  subtitle: string;
  explanation: DecisionExplanation;
  forecast?: StockForecast | null;
}

const SIMULATOR_ID = "simulator-panel";

function ApproverKeyForm({ onSubmit }: { onSubmit: (key: string) => void }) {
  const [value, setValue] = useState("");
  const submit = (event: FormEvent) => {
    event.preventDefault();
    onSubmit(value);
  };
  return (
    <form className="dark-field" onSubmit={submit}>
      <KeyRound size={14} />
      <label htmlFor="approver-key">Approver key</label>
      <input
        id="approver-key"
        className="dark-input"
        type="password"
        autoComplete="off"
        value={value}
        onChange={(event) => setValue(event.target.value)}
      />
      <button type="submit" className="btn btn-dark btn-sm">
        Save
      </button>
    </form>
  );
}

export function App() {
  const state = useSupplyAnalysis();
  const { data, presets, health, busy, error } = state;
  const [activeTab, setActiveTab] = useState<TabKey>("overview");
  const [showSimulator, setShowSimulator] = useState(false);
  const [selectedFacilityId, setSelectedFacilityId] = useState<string | null>(null);
  const [drawer, setDrawer] = useState<DrawerState | null>(null);

  const openForecast = useCallback((fc: StockForecast) => {
    setDrawer({
      title: `${fc.facility_name} — ${fc.medicine_name}`,
      subtitle: `${RISK_LABEL[fc.risk_level]} · ${fc.on_hand_units} units on hand`,
      explanation: fc.explanation,
      forecast: fc,
    });
  }, []);

  const openProposal = useCallback((p: TransferProposal) => {
    setDrawer({
      title: `Transfer proposal ${p.id}`,
      subtitle: `${p.from_facility_name} → ${p.to_facility_name} (${p.medicine_name})`,
      explanation: p.explanation,
    });
  }, []);

  const openProcurement = useCallback((po: ProcurementRecommendation) => {
    setDrawer({
      title: `Purchase recommendation ${po.id}`,
      subtitle: `${po.facility_name} — ${po.medicine_name}`,
      explanation: po.explanation,
    });
  }, []);

  const closeDrawer = useCallback(() => setDrawer(null), []);

  const switchPreset = (presetId: string) => {
    setSelectedFacilityId(null);
    state.switchPreset(presetId);
  };

  const tabs = useMemo<TabDefinition<TabKey>[]>(
    () => [
      { id: "overview", label: "Network & inventory", icon: <LayoutGrid size={15} /> },
      {
        id: "redistribution",
        label: "Smart redistribution",
        icon: <ArrowRightLeft size={15} />,
        count: data?.transfer_proposals.length ?? 0,
      },
      {
        id: "expiry",
        label: "Expiry watch",
        icon: <Clock size={15} />,
        count: data?.expiry_risks.filter((e) => e.unconsumable_surplus_units > 0).length ?? 0,
      },
      {
        id: "procurement",
        label: "Procurement plan",
        icon: <ShoppingCart size={15} />,
        count: data?.procurement_recommendations.length ?? 0,
      },
    ],
    [data],
  );

  return (
    <>
      <a className="skip-link" href="#main">
        Skip to main content
      </a>
      <header className="topbar">
        <div className="brand">
          <div className="brand-icon" aria-hidden="true">
            <ShieldAlert size={20} />
          </div>
          <div>
            <h1>MedSupply AI</h1>
            <p>Predict stockouts · prevent expiry waste · redistribute across facilities</p>
          </div>
        </div>

        <div className="topbar-controls">
          {presets.length > 0 && data && (
            <div className="dark-field">
              <label htmlFor="preset-select">Scenario</label>
              <select
                id="preset-select"
                className="preset-select"
                value={data.preset_id}
                disabled={busy}
                onChange={(event) => switchPreset(event.target.value)}
              >
                {presets.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </div>
          )}
          <button
            type="button"
            className="btn btn-dark"
            aria-expanded={showSimulator}
            aria-controls={SIMULATOR_ID}
            onClick={() => setShowSimulator((open) => !open)}
          >
            <SlidersHorizontal size={15} /> What-if simulator
          </button>
          <button type="button" className="btn btn-dark" disabled={busy || !data} onClick={state.reset}>
            <RefreshCw size={15} /> Reset
          </button>
          <a className="btn btn-dark" href={api.planExportUrl} download>
            <Download size={15} /> Export plan (CSV)
          </a>
          {health?.approval_auth_required && <ApproverKeyForm onSubmit={state.setApproverKey} />}
        </div>
      </header>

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
                      selectedFacilityId={selectedFacilityId}
                      onSelectFacility={setSelectedFacilityId}
                    />
                    <InventoryMatrix
                      facilities={data.facilities}
                      medicines={data.medicines}
                      forecasts={data.forecasts}
                      selectedFacilityId={selectedFacilityId}
                      onSelectForecast={openForecast}
                    />
                  </div>
                )}
                {activeTab === "redistribution" && (
                  <RedistributionBoard
                    proposals={data.transfer_proposals}
                    actionLog={data.transfer_action_log}
                    busy={busy}
                    onAction={state.transferAction}
                    onInspect={openProposal}
                  />
                )}
                {activeTab === "expiry" && <ExpiryWatchlist items={data.expiry_risks} />}
                {activeTab === "procurement" && (
                  <ProcurementTable
                    recommendations={data.procurement_recommendations}
                    busy={busy}
                    onAction={state.procurementAction}
                    onInspect={openProcurement}
                  />
                )}
              </Suspense>
            </div>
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

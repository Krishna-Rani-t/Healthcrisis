import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, api, isAbortError, setApproverKey as storeApproverKey } from "../api/client";
import type {
  HealthInfo,
  NetworkAnalysisResponse,
  PresetInfo,
  ProcurementAction,
  SimulationParams,
  TransferAction,
} from "../types/supply";
import { useDebouncedCallback } from "./useDebouncedCallback";

export const SIMULATION_DEBOUNCE_MS = 300;

type Task = (signal: AbortSignal) => Promise<NetworkAnalysisResponse>;

export interface SupplyAnalysisState {
  data: NetworkAnalysisResponse | null;
  presets: PresetInfo[];
  health: HealthInfo | null;
  busy: boolean;
  error: string | null;
  announcement: string;
  /** Increments whenever the scenario is reset, so draft UI state can be re-initialised. */
  scenarioVersion: number;
  switchPreset: (presetId: string) => void;
  reset: () => void;
  simulate: (params: SimulationParams) => void;
  transferAction: (id: string, action: TransferAction, quantity?: number) => void;
  procurementAction: (id: string, action: ProcurementAction) => void;
  setApproverKey: (key: string) => void;
  dismissError: () => void;
}

function messageFor(error: unknown): string {
  if (error instanceof ApiError && error.status === 401) {
    return "An approver key is required for this action. Enter it in the header and try again.";
  }
  if (error instanceof ApiError && error.status === 429) {
    return "Too many requests in a short time. Please wait a moment and retry.";
  }
  if (error instanceof Error && error.message) return error.message;
  return "Unexpected error while contacting the MedSupply service.";
}

/** Owns all server state for the dashboard and serialises requests (latest wins). */
export function useSupplyAnalysis(): SupplyAnalysisState {
  const [data, setData] = useState<NetworkAnalysisResponse | null>(null);
  const [presets, setPresets] = useState<PresetInfo[]>([]);
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const [scenarioVersion, setScenarioVersion] = useState(0);
  const inFlight = useRef<AbortController | null>(null);

  const run = useCallback(async (task: Task, successMessage: string) => {
    inFlight.current?.abort(); // a newer request supersedes any pending one
    const controller = new AbortController();
    inFlight.current = controller;
    setBusy(true);
    setError(null);
    try {
      const next = await task(controller.signal);
      setData(next);
      setAnnouncement(successMessage);
    } catch (err) {
      if (!isAbortError(err)) setError(messageFor(err));
    } finally {
      if (inFlight.current === controller) {
        inFlight.current = null;
        setBusy(false);
      }
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    Promise.all([
      api.health(controller.signal),
      api.listPresets(controller.signal),
      api.getAnalysis(controller.signal),
    ])
      .then(([healthInfo, presetList, analysis]) => {
        setHealth(healthInfo);
        setPresets(presetList);
        setData(analysis);
        setAnnouncement(`Loaded ${analysis.preset_name}.`);
      })
      .catch((err: unknown) => {
        if (!isAbortError(err)) setError(messageFor(err));
      })
      .finally(() => {
        if (!controller.signal.aborted) setBusy(false);
      });
    return () => controller.abort();
  }, []);

  const switchPreset = useCallback(
    (presetId: string) => {
      setScenarioVersion((v) => v + 1);
      void run((signal) => api.resetScenario(presetId, signal), "Scenario loaded.");
    },
    [run],
  );

  const reset = useCallback(() => {
    setScenarioVersion((v) => v + 1);
    void run((signal) => api.resetScenario(undefined, signal), "Scenario reset to its original inventory.");
  }, [run]);

  const simulate = useDebouncedCallback((params: SimulationParams) => {
    void run((signal) => api.runAnalysis(params, signal), "Simulation updated.");
  }, SIMULATION_DEBOUNCE_MS);

  const transferAction = useCallback(
    (id: string, action: TransferAction, quantity?: number) => {
      const verb = { approve: "approved", reject: "rejected", execute: "executed", update_qty: "updated" }[
        action
      ];
      void run((signal) => api.actOnTransfer(id, action, quantity, signal), `Transfer ${id} ${verb}.`);
    },
    [run],
  );

  const procurementAction = useCallback(
    (id: string, action: ProcurementAction) => {
      const verb = action === "approve" ? "approved" : "rejected";
      void run((signal) => api.actOnProcurement(id, action, signal), `Purchase order ${id} ${verb}.`);
    },
    [run],
  );

  const setApproverKey = useCallback((key: string) => {
    storeApproverKey(key);
    setError(null);
  }, []);

  const dismissError = useCallback(() => setError(null), []);

  return {
    data,
    presets,
    health,
    busy,
    error,
    announcement,
    scenarioVersion,
    switchPreset,
    reset,
    simulate,
    transferAction,
    procurementAction,
    setApproverKey,
    dismissError,
  };
}

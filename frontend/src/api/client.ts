import type {
  AssistantContext,
  CopilotAnswer,
  HealthInfo,
  NetworkAnalysisResponse,
  PresetInfo,
  ProcurementAction,
  SimulationParams,
  TransferAction,
} from "../types/supply";

const BASE = "/api";
const DEFAULT_TIMEOUT_MS = 20_000;

/** Error carrying the HTTP status so the UI can react (e.g. 401 -> ask for approver key). */
export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

// The approver key lives only in memory (never localStorage) to limit exposure to XSS.
let approverKey: string | null = null;

export function setApproverKey(key: string | null): void {
  approverKey = key && key.trim() ? key.trim() : null;
}

export function hasApproverKey(): boolean {
  return approverKey !== null;
}

export function isAbortError(error: unknown): boolean {
  return error instanceof DOMException && error.name === "AbortError";
}

/** Turn FastAPI error payloads ({detail: string | [{msg}]}) into a readable message. */
export function describeError(status: number, bodyText: string): string {
  try {
    const parsed: unknown = JSON.parse(bodyText);
    const detail = (parsed as { detail?: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      return detail
        .map((d: unknown) => (d as { msg?: string }).msg)
        .filter(Boolean)
        .join("; ");
    }
  } catch {
    /* non-JSON body: fall through */
  }
  return `Request failed (${status})`;
}

interface RequestOptions {
  method?: "GET" | "POST";
  body?: unknown;
  signal?: AbortSignal;
}

async function request<T>(path: string, { method = "GET", body, signal }: RequestOptions = {}): Promise<T> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), DEFAULT_TIMEOUT_MS);
  const forwardAbort = () => controller.abort();
  signal?.addEventListener("abort", forwardAbort, { once: true });

  const headers: Record<string, string> = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (approverKey) headers["X-API-Key"] = approverKey;

  try {
    const res = await fetch(`${BASE}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: controller.signal,
      credentials: "same-origin",
    });
    if (!res.ok) {
      throw new ApiError(res.status, describeError(res.status, await res.text()));
    }
    return (await res.json()) as T;
  } finally {
    clearTimeout(timeout);
    signal?.removeEventListener("abort", forwardAbort);
  }
}

export const api = {
  health: (signal?: AbortSignal) => request<HealthInfo>("/health", { signal }),
  listPresets: (signal?: AbortSignal) => request<PresetInfo[]>("/presets", { signal }),
  getAnalysis: (signal?: AbortSignal) => request<NetworkAnalysisResponse>("/analysis", { signal }),
  runAnalysis: (params: SimulationParams, signal?: AbortSignal) =>
    request<NetworkAnalysisResponse>("/analysis", { method: "POST", body: params, signal }),
  resetScenario: (presetId?: string, signal?: AbortSignal) =>
    request<NetworkAnalysisResponse>(
      presetId ? `/reset?preset_id=${encodeURIComponent(presetId)}` : "/reset",
      { method: "POST", signal },
    ),
  actOnTransfer: (proposalId: string, action: TransferAction, quantity?: number, signal?: AbortSignal) =>
    request<NetworkAnalysisResponse>(`/transfers/${encodeURIComponent(proposalId)}/action`, {
      method: "POST",
      body: quantity === undefined ? { action } : { action, quantity },
      signal,
    }),
  actOnProcurement: (recId: string, action: ProcurementAction, signal?: AbortSignal) =>
    request<NetworkAnalysisResponse>(`/procurement/${encodeURIComponent(recId)}/action`, {
      method: "POST",
      body: { action },
      signal,
    }),
  askCopilot: (question: string, context: AssistantContext, signal?: AbortSignal) =>
    request<CopilotAnswer>("/copilot", { method: "POST", body: { question, context }, signal }),
  planExportUrl: `${BASE}/export/plan.csv`,
};

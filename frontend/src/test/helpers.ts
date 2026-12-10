import axe from "axe-core";
import { vi } from "vitest";
import type { HealthInfo, NetworkAnalysisResponse, PresetInfo } from "../types/supply";
import analysisJson from "./fixtures/analysis.json";

/** Real backend output for the Facility A/B/C scenario (regenerate with the backend if models change). */
export const analysis = analysisJson as unknown as NetworkAnalysisResponse;

export const presets: PresetInfo[] = [
  { id: "regional_network", name: "Regional Health Network", description: "6 facilities" },
  { id: "example_3x3", name: "Classic 3-Facility Scenario", description: "A/B/C" },
];

export const health: HealthInfo = {
  status: "ok",
  version: "2.0.0",
  copilot_backend: "rules",
  approval_auth_required: false,
};

export function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

type Handler = (url: string, init?: RequestInit) => Response | Promise<Response>;

/** Installs a fetch mock routing by path; returns the spy for assertions. */
export function mockApi(overrides: Record<string, Handler> = {}) {
  const routes: Record<string, Handler> = {
    "GET /api/health": () => jsonResponse(health),
    "GET /api/presets": () => jsonResponse(presets),
    "GET /api/analysis": () => jsonResponse(analysis),
    "POST /api/analysis": () => jsonResponse(analysis),
    "POST /api/reset": () => jsonResponse(analysis),
    "POST /api/copilot": () =>
      jsonResponse({
        answer: "Predicted stockout risks:\n- Facility A",
        source: "rules",
        model: null,
        grounded_on: [],
      }),
    ...overrides,
  };
  const spy = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const path = url.split("?")[0] ?? url;
    const method = init?.method ?? "GET";
    const exact = routes[`${method} ${path}`];
    const prefix = Object.entries(routes).find(([key]) => {
      const [m, p] = key.split(" ");
      return m === method && p !== undefined && p.endsWith("*") && path.startsWith(p.slice(0, -1));
    });
    const handler = exact ?? prefix?.[1];
    if (!handler) return jsonResponse({ detail: `No mock for ${method} ${path}` }, 404);
    return handler(url, init);
  });
  vi.stubGlobal("fetch", spy);
  return spy;
}

/** Runs axe-core and returns violations (excluding colour contrast, which jsdom cannot compute). */
export async function axeViolations(container: Element) {
  const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
  return results.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.length})`);
}

import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, describeError, hasApproverKey, isAbortError, setApproverKey } from "../api/client";
import { useDebouncedCallback } from "../hooks/useDebouncedCallback";
import { forecastDrawer, procurementDrawer, transferDrawer } from "../lib/drawer";
import { formatCurrency, formatDays, formatNumber, formatPercent, shortName, toCanvas } from "../lib/format";
import { analysis, jsonResponse, mockApi } from "../test/helpers";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
  setApproverKey(null);
});

describe("format helpers", () => {
  it("formats numbers, currency, days and percentages", () => {
    expect(formatCurrency(1466)).toBe("$1,466");
    expect(formatNumber(12345)).toBe("12,345");
    expect(formatDays(3.64)).toBe("3.6d");
    expect(formatPercent(0.934)).toBe("93%");
  });

  it("shortens facility names and maps coordinates", () => {
    expect(shortName("Facility A (Metro General)")).toBe("Facility A");
    expect(shortName("St. Jude Central Medical Hub", 10)).toBe("St. Jude …");
    expect(toCanvas(0, 0)).toEqual({ cx: 40, cy: 35 });
    expect(toCanvas(100, 100)).toEqual({ cx: 600, cy: 325 });
  });
});

describe("api client", () => {
  it("parses FastAPI error payloads", () => {
    expect(describeError(404, JSON.stringify({ detail: "Not found" }))).toBe("Not found");
    expect(describeError(422, JSON.stringify({ detail: [{ msg: "too big" }, { msg: "bad" }] }))).toBe(
      "too big; bad",
    );
    expect(describeError(500, "<html>")).toBe("Request failed (500)");
    expect(describeError(500, JSON.stringify({ other: 1 }))).toBe("Request failed (500)");
  });

  it("throws ApiError with status for failed requests", async () => {
    mockApi({ "GET /api/presets": () => jsonResponse({ detail: "nope" }, 503) });
    const error = await api.listPresets().catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(503);
    expect((error as ApiError).message).toBe("nope");
  });

  it("sends JSON bodies, encodes ids and attaches the approver key only when set", async () => {
    const spy = mockApi({ "POST /api/transfers/*": () => jsonResponse({}) });
    await api.actOnTransfer("TRF-1/../x", "update_qty", 5);
    const [url, init] = spy.mock.calls[0]!;
    expect(String(url)).toBe("/api/transfers/TRF-1%2F..%2Fx/action");
    expect(JSON.parse(String(init?.body))).toEqual({ action: "update_qty", quantity: 5 });
    expect((init?.headers as Record<string, string>)["X-API-Key"]).toBeUndefined();

    setApproverKey("  secret  ");
    expect(hasApproverKey()).toBe(true);
    await api.actOnTransfer("TRF-2", "approve");
    const headers = spy.mock.calls[1]?.[1]?.headers as Record<string, string>;
    expect(headers["X-API-Key"]).toBe("secret");
    setApproverKey("   ");
    expect(hasApproverKey()).toBe(false);
  });

  it("forwards caller aborts to fetch", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        (_url: string, init?: RequestInit) =>
          new Promise((_resolve, reject) => {
            init?.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
          }),
      ),
    );
    const controller = new AbortController();
    const pending = api.getAnalysis(controller.signal);
    controller.abort();
    const error = await pending.catch((e: unknown) => e);
    expect(isAbortError(error)).toBe(true);
    expect(isAbortError(new Error("x"))).toBe(false);
  });

  it("builds reset and procurement URLs", async () => {
    const spy = mockApi({ "POST /api/procurement/*": () => jsonResponse({}) });
    await api.resetScenario();
    await api.resetScenario("example_3x3");
    await api.actOnProcurement("PO-1", "reject");
    await api.askCopilot("why?", { role: "network_coordinator", facility_id: null });
    const urls = spy.mock.calls.map(([u]) => String(u));
    expect(urls).toEqual([
      "/api/reset",
      "/api/reset?preset_id=example_3x3",
      "/api/procurement/PO-1/action",
      "/api/copilot",
    ]);
    expect(api.planExportUrl).toBe("/api/export/plan.csv");
  });
});

describe("useDebouncedCallback", () => {
  it("only fires the last call after the delay", () => {
    vi.useFakeTimers();
    const fn = vi.fn();
    const { result, unmount } = renderHook(() => useDebouncedCallback(fn, 300));
    act(() => {
      result.current(1);
      result.current(2);
      result.current(3);
    });
    expect(fn).not.toHaveBeenCalled();
    act(() => vi.advanceTimersByTime(300));
    expect(fn).toHaveBeenCalledTimes(1);
    expect(fn).toHaveBeenCalledWith(3);
    act(() => result.current(4));
    unmount();
    act(() => vi.advanceTimersByTime(300));
    expect(fn).toHaveBeenCalledTimes(1); // pending call cancelled on unmount
  });
});

describe("drawer content builders", () => {
  it("titles each explained record and keeps its explanation", () => {
    const fc = analysis.forecasts[0]!;
    const forecast = forecastDrawer(fc);
    expect(forecast.title).toBe(`${fc.facility_name} — ${fc.medicine_name}`);
    expect(forecast.forecast).toBe(fc);
    expect(forecast.subtitle).toContain(`${fc.on_hand_units} units on hand`);

    const transfer = transferDrawer(analysis.transfer_proposals[0]!);
    expect(transfer.title).toMatch(/^Transfer proposal TRF-/);
    expect(transfer.forecast).toBeUndefined();

    const po = analysis.procurement_recommendations[0]!;
    expect(procurementDrawer(po)).toMatchObject({
      title: `Purchase recommendation ${po.id}`,
      explanation: po.explanation,
    });
  });
});

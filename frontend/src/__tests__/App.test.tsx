import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { analysis, axeViolations, jsonResponse, mockApi } from "../test/helpers";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

async function renderLoaded() {
  const user = userEvent.setup();
  const utils = render(<App />);
  await screen.findByRole("heading", { name: /network key indicators/i });
  return { user, ...utils };
}

describe("App", () => {
  it("loads the analysis and shows KPIs, brief and copilot", async () => {
    mockApi();
    await renderLoaded();
    expect(screen.getByText(`${analysis.kpis.critical_stockout_risks} critical`)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /ai decision brief/i })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /supply assistant/i })).toBeInTheDocument();
    expect(await screen.findByText(/Predicted stockout risks/)).toBeInTheDocument(); // proactive briefing
    expect(screen.getByRole("status")).toHaveTextContent(/Loaded/);
  });

  it("has no detectable accessibility violations", async () => {
    mockApi();
    const { container } = await renderLoaded();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("opens the AI explanation dialog from a matrix cell and closes with Escape", async () => {
    mockApi();
    const { user } = await renderLoaded();
    const cell = screen.getByRole("button", {
      name: /Medicine X \(Ceftriaxone IV\) at Facility A.*Critical/,
    });
    await user.click(cell);
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/CRITICAL: Facility A/)).toBeInTheDocument();
    expect(within(dialog).getByRole("img", { name: /Stock falls from 5 units/ })).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(cell).toHaveFocus();
  });

  it("switches tabs with the keyboard and lazy-loads views", async () => {
    mockApi();
    const { user } = await renderLoaded();
    const overview = screen.getByRole("tab", { name: /network & inventory/i });
    overview.focus();
    await user.keyboard("{ArrowRight}");
    expect(screen.getByRole("tab", { name: /smart redistribution/i })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(
      await screen.findByRole("heading", { name: /smart redistribution proposals/i }),
    ).toBeInTheDocument();
    await user.keyboard("{End}");
    expect(await screen.findByRole("heading", { name: /net-aware procurement plan/i })).toBeInTheDocument();
    await user.keyboard("{Home}");
    expect(await screen.findByRole("heading", { name: /regional supply network/i })).toBeInTheDocument();
    await user.keyboard("{ArrowLeft}{ArrowLeft}");
    expect(await screen.findByRole("heading", { name: /expiry intelligence/i })).toBeInTheDocument();
  });

  it("sends transfer approvals to the API and announces the result", async () => {
    const transfer = analysis.transfer_proposals[0]!;
    const approved = {
      ...analysis,
      transfer_proposals: analysis.transfer_proposals.map((t) =>
        t.id === transfer.id ? { ...t, status: "approved" } : t,
      ),
    };
    const fetchSpy = mockApi({ "POST /api/transfers/*": () => jsonResponse(approved) });
    const { user } = await renderLoaded();
    await user.click(screen.getByRole("tab", { name: /smart redistribution/i }));
    await user.click(await screen.findByRole("button", { name: `Approve transfer ${transfer.id}` }));
    await waitFor(() =>
      expect(screen.getByRole("status")).toHaveTextContent(`Transfer ${transfer.id} approved.`),
    );
    const call = fetchSpy.mock.calls.find(([url]) => String(url).includes("/transfers/"));
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({ action: "approve" });
  });

  it("shows API errors in an alert that can be dismissed", async () => {
    mockApi({ "POST /api/reset": () => jsonResponse({ detail: "Unknown preset_id: x" }, 404) });
    const { user } = await renderLoaded();
    await user.click(screen.getByRole("button", { name: /^reset$/i }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Unknown preset_id: x");
    await user.click(screen.getByRole("button", { name: /dismiss error/i }));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows a load error when the backend is unreachable", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    render(<App />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Failed to fetch");
    expect(screen.getByText(/unable to load data/i)).toBeInTheDocument();
  });

  it("debounces what-if simulation requests", async () => {
    const fetchSpy = mockApi();
    const { user } = await renderLoaded();
    await user.click(screen.getByRole("button", { name: /what-if simulator/i }));
    const slider = screen.getByLabelText(/demand surge multiplier/i);
    for (const value of ["1.1", "1.2", "1.3"]) fireEvent.change(slider, { target: { value } });
    expect(slider).toHaveAttribute("aria-valuetext", "1.3×");
    await waitFor(
      () =>
        expect(
          fetchSpy.mock.calls.filter(
            ([url, init]) => init?.method === "POST" && String(url) === "/api/analysis",
          ).length,
        ).toBe(1),
      { timeout: 2000 },
    );
    const post = fetchSpy.mock.calls.find(
      ([url, init]) => init?.method === "POST" && String(url) === "/api/analysis",
    );
    expect(JSON.parse(String(post?.[1]?.body)).demand_surge_multiplier).toBeCloseTo(1.3);
  });

  it("asks for an approver key when the backend requires one", async () => {
    const fetchSpy = mockApi({
      "GET /api/health": () =>
        jsonResponse({ status: "ok", version: "2", copilot_backend: "gemini", approval_auth_required: true }),
      "POST /api/procurement/*": () => jsonResponse(analysis),
    });
    const { user } = await renderLoaded();
    await user.type(screen.getByLabelText(/approver key/i), "k3y");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await user.click(screen.getByRole("tab", { name: /procurement plan/i }));
    const po = analysis.procurement_recommendations[0]!;
    await user.click(await screen.findByRole("button", { name: `Approve purchase order ${po.id}` }));
    await waitFor(() =>
      expect(fetchSpy.mock.calls.some(([url]) => String(url).includes("/procurement/"))).toBe(true),
    );
    const call = fetchSpy.mock.calls.find(([url]) => String(url).includes("/procurement/"));
    expect((call?.[1]?.headers as Record<string, string>)["X-API-Key"]).toBe("k3y");
    expect(screen.getByText(/powered by the Google Gemini/i)).toBeInTheDocument();
  });
});

import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CopilotPanel } from "../components/CopilotPanel";
import { DecisionDrawer } from "../components/DecisionDrawer";
import { ExpiryWatchlist } from "../components/ExpiryWatchlist";
import { InventoryMatrix } from "../components/InventoryMatrix";
import { NetworkMap } from "../components/NetworkMap";
import { ProcurementTable } from "../components/ProcurementTable";
import { RedistributionBoard } from "../components/RedistributionBoard";
import { SimulatorPanel } from "../components/SimulatorPanel";
import { analysis, axeViolations, jsonResponse, mockApi } from "../test/helpers";

afterEach(() => vi.unstubAllGlobals());

describe("InventoryMatrix", () => {
  it("renders an accessible table and filters by facility", async () => {
    const onSelect = vi.fn();
    const { rerender, container } = render(
      <InventoryMatrix
        facilities={analysis.facilities}
        medicines={analysis.medicines}
        forecasts={analysis.forecasts}
        selectedFacilityId={null}
        onSelectForecast={onSelect}
      />,
    );
    expect(screen.getAllByRole("columnheader")).toHaveLength(analysis.facilities.length + 1);
    expect(screen.getAllByRole("rowheader")).toHaveLength(analysis.medicines.length);
    await userEvent.click(screen.getAllByRole("button")[0]!);
    expect(onSelect).toHaveBeenCalledTimes(1);
    expect(await axeViolations(container)).toEqual([]);

    rerender(
      <InventoryMatrix
        facilities={analysis.facilities}
        medicines={analysis.medicines}
        forecasts={analysis.forecasts.filter((f) => f.medicine_id !== "med-z")}
        selectedFacilityId="fac-a"
        onSelectForecast={onSelect}
      />,
    );
    expect(screen.getAllByRole("columnheader")).toHaveLength(2);
    expect(screen.getByText("Not stocked")).toBeInTheDocument();
  });
});

describe("NetworkMap", () => {
  it("lets keyboard users select and clear a facility", async () => {
    const onSelect = vi.fn();
    const props = {
      facilities: analysis.facilities,
      routes: analysis.routes,
      proposals: analysis.transfer_proposals,
      disruptedRoutes: ["fac-a->fac-b"],
      onSelectFacility: onSelect,
    };
    const { rerender, container } = render(<NetworkMap {...props} selectedFacilityId={null} />);
    const node = screen.getByRole("button", { name: /^Facility A \(Metro General\)/ });
    node.focus();
    await userEvent.keyboard("{Enter}");
    expect(onSelect).toHaveBeenLastCalledWith("fac-a");
    await userEvent.keyboard("x");
    expect(onSelect).toHaveBeenCalledTimes(1);
    expect(screen.getByText("DISRUPTED")).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);

    rerender(<NetworkMap {...props} selectedFacilityId="fac-a" />);
    expect(screen.getByRole("button", { name: /^Facility A/ })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(screen.getByRole("button", { name: "Show all facilities" }));
    expect(onSelect).toHaveBeenLastCalledWith(null);
    screen.getByRole("button", { name: /^Facility A/ }).focus();
    await userEvent.keyboard(" ");
    expect(onSelect).toHaveBeenLastCalledWith(null);
  });
});

describe("SimulatorPanel", () => {
  const baseProps = {
    id: "sim",
    initialParams: analysis.simulation_params,
    facilities: analysis.facilities,
    medicines: analysis.medicines,
    routes: analysis.routes,
    busy: false,
    onReset: vi.fn(),
  };

  it("labels every control and emits updated parameters", async () => {
    const onChange = vi.fn();
    const { container } = render(<SimulatorPanel {...baseProps} onChange={onChange} />);
    fireEvent.change(screen.getByLabelText(/supplier lead-time delay/i), { target: { value: "4" } });
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ lead_time_delay_days: 4 }));
    await userEvent.selectOptions(screen.getByLabelText(/surge target facility/i), "fac-b");
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ surge_facility_id: "fac-b" }));
    await userEvent.selectOptions(screen.getByLabelText(/surge target medicine/i), "");
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ surge_medicine_id: null }));
    expect(await axeViolations(container)).toEqual([]);
  });

  it("toggles route disruptions as pressed buttons", async () => {
    const onChange = vi.fn();
    render(<SimulatorPanel {...baseProps} onChange={onChange} />);
    const pill = screen.getAllByRole("button", { name: /corridor/ })[0]!;
    await userEvent.click(pill);
    expect(pill).toHaveAttribute("aria-pressed", "true");
    expect(onChange.mock.lastCall?.[0].disrupted_routes).toEqual(["fac-a->fac-b"]);
    await userEvent.click(pill);
    expect(onChange.mock.lastCall?.[0].disrupted_routes).toEqual([]);
  });
});

describe("RedistributionBoard", () => {
  it("approves, rejects, executes and validates quantity edits", async () => {
    const onAction = vi.fn();
    const onInspect = vi.fn();
    const [first, second] = analysis.transfer_proposals;
    const proposals = [first!, { ...second!, status: "rejected" as const }];
    const { container } = render(
      <RedistributionBoard
        proposals={proposals}
        actionLog={["[10:00:00 UTC] Approved TRF-1"]}
        busy={false}
        onAction={onAction}
        onInspect={onInspect}
      />,
    );
    expect(await axeViolations(container)).toEqual([]);
    expect(screen.queryByRole("button", { name: `Approve transfer ${second!.id}` })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: `Approve transfer ${first!.id}` }));
    expect(onAction).toHaveBeenLastCalledWith(first!.id, "approve");
    await userEvent.click(screen.getByRole("button", { name: new RegExp(`Execute transfer ${first!.id}`) }));
    expect(onAction).toHaveBeenLastCalledWith(first!.id, "execute");
    await userEvent.click(screen.getByRole("button", { name: `Reject transfer ${first!.id}` }));
    expect(onAction).toHaveBeenLastCalledWith(first!.id, "reject");
    await userEvent.click(screen.getByRole("button", { name: new RegExp(`Why transfer ${first!.id}`) }));
    expect(onInspect).toHaveBeenCalledWith(first);

    await userEvent.click(screen.getByRole("button", { name: new RegExp(`Edit quantity of ${first!.id}`) }));
    const input = screen.getByLabelText(new RegExp(`Quantity for ${first!.id}`));
    await userEvent.clear(input);
    await userEvent.type(input, String(first!.max_quantity + 1));
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByRole("button", { name: /save quantity/i })).toBeDisabled();
    await userEvent.clear(input);
    await userEvent.type(input, "3");
    await userEvent.click(screen.getByRole("button", { name: /save quantity/i }));
    expect(onAction).toHaveBeenLastCalledWith(first!.id, "update_qty", 3);
    expect(screen.getByText(/Approved TRF-1/)).toBeInTheDocument();
  });

  it("supports cancelling an edit and shows an empty state", async () => {
    const { rerender } = render(
      <RedistributionBoard
        proposals={analysis.transfer_proposals.slice(0, 1)}
        actionLog={[]}
        busy={false}
        onAction={vi.fn()}
        onInspect={vi.fn()}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: /Edit quantity/ }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("spinbutton")).not.toBeInTheDocument();
    rerender(
      <RedistributionBoard
        proposals={[]}
        actionLog={[]}
        busy={false}
        onAction={vi.fn()}
        onInspect={vi.fn()}
      />,
    );
    expect(screen.getByText(/No transfers are needed/)).toBeInTheDocument();
  });
});

describe("ExpiryWatchlist and ProcurementTable", () => {
  it("render accessible tables and empty states", async () => {
    const { container, rerender } = render(<ExpiryWatchlist items={analysis.expiry_risks} />);
    expect(screen.getAllByRole("img", { name: /of the batch will be used/ }).length).toBe(
      analysis.expiry_risks.length,
    );
    expect(await axeViolations(container)).toEqual([]);
    rerender(<ExpiryWatchlist items={[]} />);
    expect(screen.getByText(/No batches inside the expiry window/)).toBeInTheDocument();
  });

  it("procurement actions call back with the PO id", async () => {
    const onAction = vi.fn();
    const onInspect = vi.fn();
    const recs = analysis.procurement_recommendations;
    const { container, rerender } = render(
      <ProcurementTable recommendations={recs} busy={false} onAction={onAction} onInspect={onInspect} />,
    );
    expect(await axeViolations(container)).toEqual([]);
    await userEvent.click(screen.getByRole("button", { name: `Reject purchase order ${recs[0]!.id}` }));
    expect(onAction).toHaveBeenCalledWith(recs[0]!.id, "reject");
    await userEvent.click(screen.getByRole("button", { name: new RegExp(`Why order ${recs[0]!.id}`) }));
    expect(onInspect).toHaveBeenCalledWith(recs[0]);
    rerender(
      <ProcurementTable recommendations={[]} busy={false} onAction={onAction} onInspect={onInspect} />,
    );
    expect(screen.getByText(/no purchase orders needed/i)).toBeInTheDocument();
  });
});

describe("DecisionDrawer", () => {
  it("is a modal dialog that traps focus and closes from the backdrop", async () => {
    const onClose = vi.fn();
    const forecast = analysis.forecasts[0]!;
    const { container } = render(
      <DecisionDrawer
        title="Title"
        subtitle="Sub"
        explanation={forecast.explanation}
        forecast={forecast}
        onClose={onClose}
      />,
    );
    const dialog = screen.getByRole("dialog", { name: "Title" });
    expect(dialog).toHaveAttribute("aria-modal", "true");
    const close = within(dialog).getByRole("button", { name: "Close" });
    expect(close).toHaveFocus();
    await userEvent.tab();
    expect(close).toHaveFocus(); // only one focusable element: focus wraps
    await userEvent.tab({ shift: true });
    expect(close).toHaveFocus();
    expect(await axeViolations(container)).toEqual([]);
    fireEvent.mouseDown(container.querySelector(".drawer-backdrop")!);
    expect(onClose).toHaveBeenCalledTimes(1);
    fireEvent.mouseDown(dialog);
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});

describe("CopilotPanel", () => {
  const facilities = analysis.facilities;

  function mockAssistant() {
    return mockApi({
      "POST /api/copilot": (_url, init) => {
        const body = JSON.parse(String(init?.body)) as { question: string; context: { role: string } };
        return jsonResponse({
          answer: `Answer to: ${body.question}`,
          source: body.context.role === "procurement_officer" ? "gemini" : "rules",
          model: body.context.role === "procurement_officer" ? "gemini-3.5-flash" : null,
          grounded_on: [],
          context_label: `${body.context.role} context`,
        });
      },
    });
  }

  const bodies = (spy: ReturnType<typeof mockApi>) =>
    spy.mock.calls.map(([, init]) => JSON.parse(String(init?.body)) as Record<string, unknown>);

  it("briefs the user on load and re-briefs when their role or facility changes", async () => {
    const spy = mockAssistant();
    const { container } = render(<CopilotPanel backend="rules" facilities={facilities} contextKey="a" />);
    expect(await screen.findByText("Answer to: What should I do next?")).toBeInTheDocument();
    expect(bodies(spy)[0]).toEqual({
      question: "What should I do next?",
      context: { role: "network_coordinator", facility_id: null },
    });

    await userEvent.selectOptions(screen.getByLabelText("I am a"), "facility_pharmacist");
    await userEvent.selectOptions(screen.getByLabelText("My facility"), "fac-a");
    await waitFor(() =>
      expect(bodies(spy).at(-1)).toEqual({
        question: "What should I do next?",
        context: { role: "facility_pharmacist", facility_id: "fac-a" },
      }),
    );
    expect(await screen.findByText("For the facility_pharmacist context")).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("answers typed questions in context and flags stale answers", async () => {
    const spy = mockAssistant();
    const { rerender } = render(<CopilotPanel backend="gemini" facilities={facilities} contextKey="a" />);
    await screen.findByText(/Answer to: What should I do next/);
    await userEvent.selectOptions(screen.getByLabelText("I am a"), "procurement_officer");
    await userEvent.type(screen.getByLabelText(/question for the supply assistant/i), "hi");
    await userEvent.click(screen.getByRole("button", { name: "Ask" }));
    expect(screen.getByRole("alert")).toHaveTextContent(/at least 3 characters/);

    await userEvent.type(screen.getByLabelText(/question for the supply assistant/i), "gh budget?");
    await userEvent.click(screen.getByRole("button", { name: "Ask" }));
    expect(await screen.findByText("Answer to: high budget?")).toBeInTheDocument();
    expect(screen.getByText(/Gemini · gemini-3.5-flash/)).toBeInTheDocument();
    expect(bodies(spy).at(-1)?.context).toEqual({ role: "procurement_officer", facility_id: null });

    await userEvent.click(screen.getByRole("button", { name: /which batches will expire/i }));
    expect(await screen.findByText("Answer to: Which batches will expire unused?")).toBeInTheDocument();

    rerender(<CopilotPanel backend="gemini" facilities={facilities} contextKey="b" />);
    await userEvent.click(screen.getByRole("button", { name: /refresh my briefing/i }));
    expect(await screen.findByText("Answer to: What should I do next?")).toBeInTheDocument();
    expect(screen.queryByText(/analysis changed/)).not.toBeInTheDocument();
  });

  it("drops a facility that is not in the current scenario", async () => {
    mockAssistant();
    const { rerender } = render(<CopilotPanel backend="rules" facilities={facilities} contextKey="a" />);
    await userEvent.selectOptions(screen.getByLabelText("My facility"), "fac-b");
    rerender(<CopilotPanel backend="rules" facilities={facilities.slice(0, 1)} contextKey="a" />);
    expect(screen.getByLabelText("My facility")).toHaveValue("");
  });

  it("shows backend errors", async () => {
    mockApi({ "POST /api/copilot": () => jsonResponse({ detail: "Too many requests, slow down" }, 429) });
    render(<CopilotPanel backend="rules" facilities={facilities} contextKey="a" />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Too many requests");
    expect(screen.getByText(/rule-based decision engine/)).toBeInTheDocument();
  });
});

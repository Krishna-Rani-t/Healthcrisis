import { RotateCcw, SlidersHorizontal } from "lucide-react";
import { useState, type ChangeEvent } from "react";
import { shortName } from "../lib/format";
import type { FacilityHealthSummary, Medicine, Route, SimulationParams } from "../types/supply";

interface SimulatorPanelProps {
  id: string;
  initialParams: SimulationParams;
  facilities: FacilityHealthSummary[];
  medicines: Medicine[];
  routes: Route[];
  busy: boolean;
  onChange: (next: SimulationParams) => void;
  onReset: () => void;
}

interface SliderSpec {
  key: "demand_surge_multiplier" | "lead_time_delay_days" | "safety_days" | "expiry_threshold_days";
  label: string;
  min: number;
  max: number;
  step: number;
  format: (value: number) => string;
}

const SLIDERS: SliderSpec[] = [
  {
    key: "demand_surge_multiplier",
    label: "Demand surge multiplier",
    min: 0.7,
    max: 2.5,
    step: 0.1,
    format: (v) => `${v.toFixed(1)}×`,
  },
  {
    key: "lead_time_delay_days",
    label: "Supplier lead-time delay",
    min: 0,
    max: 10,
    step: 1,
    format: (v) => `+${v} days`,
  },
  { key: "safety_days", label: "Safety stock buffer", min: 2, max: 12, step: 1, format: (v) => `${v} days` },
  {
    key: "expiry_threshold_days",
    label: "Expiry alert window",
    min: 10,
    max: 60,
    step: 5,
    format: (v) => `${v} days`,
  },
];

/**
 * What-if stress test. Keeps a local draft so sliders respond instantly while
 * the parent debounces the API call. Re-mounted (via `key`) when the scenario resets.
 */
export function SimulatorPanel({
  id,
  initialParams,
  facilities,
  medicines,
  routes,
  busy,
  onChange,
  onReset,
}: SimulatorPanelProps) {
  const [params, setParams] = useState<SimulationParams>(initialParams);
  const facilityName = new Map(facilities.map((f) => [f.facility_id, f.facility_name]));

  const update = (patch: Partial<SimulationParams>) => {
    const next = { ...params, ...patch };
    setParams(next);
    onChange(next);
  };

  const onSelect =
    (key: "surge_facility_id" | "surge_medicine_id") => (event: ChangeEvent<HTMLSelectElement>) =>
      update({ [key]: event.target.value || null });

  const toggleRoute = (routeKey: string) => {
    const disrupted = params.disrupted_routes.includes(routeKey)
      ? params.disrupted_routes.filter((r) => r !== routeKey)
      : [...params.disrupted_routes, routeKey];
    update({ disrupted_routes: disrupted });
  };

  return (
    <section id={id} className="sim-panel" aria-labelledby={`${id}-heading`}>
      <div className="sim-head">
        <div>
          <h2 id={`${id}-heading`} className="card-title">
            <SlidersHorizontal size={17} className="text-accent" /> What-if stress-test simulator
          </h2>
          <p className="card-subtitle">
            Test demand spikes, supplier delays, safety buffers and road disruptions. The analysis re-runs
            automatically.
          </p>
        </div>
        <button type="button" className="btn btn-outline btn-sm" disabled={busy} onClick={onReset}>
          <RotateCcw size={13} /> Reset scenario
        </button>
      </div>

      <div className="sim-grid">
        {SLIDERS.map((s) => {
          const inputId = `${id}-${s.key}`;
          const value = params[s.key];
          return (
            <div className="field" key={s.key}>
              <label htmlFor={inputId}>
                {s.label} ({s.format(value)})
              </label>
              <input
                id={inputId}
                type="range"
                min={s.min}
                max={s.max}
                step={s.step}
                value={value}
                aria-valuetext={s.format(value)}
                onChange={(event) => update({ [s.key]: Number(event.target.value) })}
              />
            </div>
          );
        })}

        <div className="field">
          <label htmlFor={`${id}-surge-facility`}>Surge target facility</label>
          <select
            id={`${id}-surge-facility`}
            value={params.surge_facility_id ?? ""}
            onChange={onSelect("surge_facility_id")}
          >
            <option value="">All facilities (regional outbreak)</option>
            {facilities.map((f) => (
              <option key={f.facility_id} value={f.facility_id}>
                {f.facility_name}
              </option>
            ))}
          </select>
        </div>

        <div className="field">
          <label htmlFor={`${id}-surge-medicine`}>Surge target medicine</label>
          <select
            id={`${id}-surge-medicine`}
            value={params.surge_medicine_id ?? ""}
            onChange={onSelect("surge_medicine_id")}
          >
            <option value="">All medicines</option>
            {medicines.map((m) => (
              <option key={m.id} value={m.id}>
                {m.name}
              </option>
            ))}
          </select>
        </div>
      </div>

      <fieldset>
        <legend>Toggle a transport corridor to simulate a road disruption</legend>
        <div className="chip-row">
          {routes.map((r) => {
            const key = `${r.from_facility_id}->${r.to_facility_id}`;
            const disrupted = params.disrupted_routes.includes(key);
            const from = shortName(facilityName.get(r.from_facility_id) ?? r.from_facility_id);
            const to = shortName(facilityName.get(r.to_facility_id) ?? r.to_facility_id);
            return (
              <button
                key={key}
                type="button"
                className="route-pill"
                aria-pressed={disrupted}
                onClick={() => toggleRoute(key)}
                aria-label={`${from} to ${to} corridor, ${r.transit_days} days transit${disrupted ? ", disrupted" : ""}`}
              >
                {from} ↔ {to} ({r.transit_days}d)
              </button>
            );
          })}
        </div>
      </fieldset>
    </section>
  );
}

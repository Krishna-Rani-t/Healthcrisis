import { AlertCircle, CheckCircle2, Snowflake } from "lucide-react";
import { memo, useMemo, type KeyboardEvent } from "react";
import { toCanvas } from "../lib/format";
import type { FacilityHealthSummary, Route, TransferProposal } from "../types/supply";

interface NetworkMapProps {
  facilities: FacilityHealthSummary[];
  routes: Route[];
  proposals: TransferProposal[];
  disruptedRoutes: string[];
  selectedFacilityId: string | null;
  onSelectFacility: (facilityId: string | null) => void;
}

const STATUS_STYLE = {
  critical: { ring: "#be123c", fill: "#fff1f2", label: "critical stockout risk" },
  warning: { ring: "#b45309", fill: "#fffbeb", label: "warning" },
  healthy: { ring: "#047857", fill: "#ecfdf5", label: "healthy" },
} as const;

export const NetworkMap = memo(function NetworkMap({
  facilities,
  routes,
  proposals,
  disruptedRoutes,
  selectedFacilityId,
  onSelectFacility,
}: NetworkMapProps) {
  const byId = useMemo(() => new Map(facilities.map((f) => [f.facility_id, f])), [facilities]);
  const disrupted = useMemo(() => new Set(disruptedRoutes), [disruptedRoutes]);
  const activeProposals = proposals.filter((p) => p.status !== "rejected");

  const toggle = (id: string) => onSelectFacility(selectedFacilityId === id ? null : id);
  const onNodeKey = (event: KeyboardEvent<SVGGElement>, id: string) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      toggle(id);
    }
  };

  return (
    <section className="card" aria-labelledby="map-heading">
      <div className="card-header">
        <div>
          <h2 id="map-heading" className="card-title">
            Regional supply network
          </h2>
          <p className="card-subtitle">
            Select a facility to filter the matrix. Dashed red corridors are simulated disruptions.
          </p>
        </div>
        {selectedFacilityId && (
          <button type="button" className="btn btn-outline btn-sm" onClick={() => onSelectFacility(null)}>
            Show all facilities
          </button>
        )}
      </div>
      <div className="card-body">
        <div className="map-canvas">
          <svg viewBox="0 0 640 360" role="group" aria-labelledby="map-svg-title map-svg-desc">
            <title id="map-svg-title">Facility network map</title>
            <desc id="map-svg-desc">
              {facilities.length} facilities connected by {routes.length} road corridors with{" "}
              {activeProposals.length} active transfer proposals.
            </desc>
            <defs>
              <marker
                id="arrow-transfer"
                viewBox="0 0 10 10"
                refX="8"
                refY="5"
                markerWidth="6"
                markerHeight="6"
                orient="auto-start-reverse"
              >
                <path d="M 0 1 L 10 5 L 0 9 z" fill="#0369a1" />
              </marker>
            </defs>

            {routes.map((r) => {
              const from = byId.get(r.from_facility_id);
              const to = byId.get(r.to_facility_id);
              if (!from || !to) return null;
              const a = toCanvas(from.x, from.y);
              const b = toCanvas(to.x, to.y);
              const isDisrupted =
                disrupted.has(`${r.from_facility_id}->${r.to_facility_id}`) ||
                disrupted.has(`${r.to_facility_id}->${r.from_facility_id}`);
              const mx = (a.cx + b.cx) / 2;
              const my = (a.cy + b.cy) / 2;
              return (
                <g key={`${r.from_facility_id}-${r.to_facility_id}`} aria-hidden="true">
                  <line
                    x1={a.cx}
                    y1={a.cy}
                    x2={b.cx}
                    y2={b.cy}
                    stroke={isDisrupted ? "#e11d48" : r.cold_chain_capable ? "#64748b" : "#94a3b8"}
                    strokeWidth={isDisrupted ? 2.5 : 1.75}
                    strokeDasharray={isDisrupted ? "6 4" : r.cold_chain_capable ? undefined : "3 3"}
                  />
                  <rect x={mx - 36} y={my - 12} width={72} height={14} rx={4} fill="rgba(248,250,252,0.92)" />
                  <text
                    x={mx}
                    y={my - 2}
                    textAnchor="middle"
                    fontSize={9}
                    fontWeight={600}
                    fill={isDisrupted ? "#be123c" : "#334155"}
                  >
                    {isDisrupted ? "DISRUPTED" : `${r.transit_days}d · ${r.distance_km}km`}
                  </text>
                </g>
              );
            })}

            {activeProposals.map((p, idx) => {
              const from = byId.get(p.from_facility_id);
              const to = byId.get(p.to_facility_id);
              if (!from || !to) return null;
              const a = toCanvas(from.x, from.y);
              const b = toCanvas(to.x, to.y);
              const bend = idx % 2 === 0 ? 22 : -22;
              const approved = p.status === "approved";
              return (
                <path
                  key={p.id}
                  aria-hidden="true"
                  d={`M ${a.cx} ${a.cy} Q ${(a.cx + b.cx) / 2} ${(a.cy + b.cy) / 2 - bend} ${b.cx} ${b.cy}`}
                  fill="none"
                  stroke={approved ? "#047857" : "#0369a1"}
                  strokeWidth={2.5}
                  strokeDasharray={approved ? undefined : "5 3"}
                  markerEnd="url(#arrow-transfer)"
                />
              );
            })}

            {facilities.map((fac) => {
              const { cx, cy } = toCanvas(fac.x, fac.y);
              const selected = selectedFacilityId === fac.facility_id;
              const style = STATUS_STYLE[fac.overall_status];
              const badge =
                fac.critical_count > 0
                  ? `${fac.critical_count} CRIT`
                  : fac.expiring_units > 0
                    ? `${fac.expiring_units} EXP`
                    : "OK";
              const label =
                `${fac.facility_name}, ${fac.facility_type}, status ${style.label}. ` +
                `${fac.critical_count} critical, ${fac.high_risk_count} high-risk medicines, ` +
                `${fac.expiring_units} units expiring unused` +
                `${fac.has_cold_chain ? ", cold-chain storage" : ""}. ` +
                (selected ? "Selected; press to show all facilities." : "Press to filter the matrix.");
              return (
                <g
                  key={fac.facility_id}
                  className="map-node"
                  role="button"
                  tabIndex={0}
                  aria-pressed={selected}
                  aria-label={label}
                  onClick={() => toggle(fac.facility_id)}
                  onKeyDown={(event) => onNodeKey(event, fac.facility_id)}
                >
                  {selected && (
                    <circle cx={cx} cy={cy} r={27} fill="none" stroke="#0369a1" strokeWidth={2.5} />
                  )}
                  <circle
                    className="map-node-ring"
                    cx={cx}
                    cy={cy}
                    r={20}
                    fill={style.fill}
                    stroke={style.ring}
                    strokeWidth={3}
                  />
                  <text x={cx} y={cy + 4} textAnchor="middle" fontSize={11} fontWeight={700} fill="#0f172a">
                    {badge}
                  </text>
                  <rect x={cx - 70} y={cy + 25} width={140} height={20} rx={6} fill="#fff" stroke="#cbd5e1" />
                  <text x={cx} y={cy + 38} textAnchor="middle" fontSize={10} fontWeight={600} fill="#0f172a">
                    {fac.facility_name.length > 23 ? `${fac.facility_name.slice(0, 22)}…` : fac.facility_name}
                  </text>
                  {fac.has_cold_chain && (
                    <circle cx={cx + 15} cy={cy - 15} r={7} fill="#0369a1" stroke="#fff" strokeWidth={1.5} />
                  )}
                </g>
              );
            })}
          </svg>
        </div>
        <ul className="legend" aria-label="Map legend">
          <li>
            <AlertCircle size={14} className="text-critical" /> Critical stockout
          </li>
          <li>
            <AlertCircle size={14} className="text-high" /> Warning / expiry
          </li>
          <li>
            <CheckCircle2 size={14} className="text-healthy" /> Healthy
          </li>
          <li>
            <Snowflake size={14} className="text-accent" /> Cold-chain node
          </li>
          <li className="text-accent">Dashed blue arc = proposed transfer · solid green = approved</li>
        </ul>
      </div>
    </section>
  );
});

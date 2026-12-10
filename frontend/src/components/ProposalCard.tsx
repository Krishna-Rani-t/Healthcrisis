import { ArrowRight, Check, CheckCircle2, Info, Play, Snowflake, X } from "lucide-react";
import { useState } from "react";
import { formatPercent } from "../lib/format";
import type { TransferAction, TransferProposal } from "../types/supply";

function ConstraintBadge({ ok, okText, warnText }: { ok: boolean; okText: string; warnText: string }) {
  return (
    <li className={`badge ${ok ? "badge-ok" : "badge-warning"}`}>
      <CheckCircle2 size={11} /> {ok ? okText : warnText}
    </li>
  );
}

function QuantityEditor({
  proposal,
  busy,
  onSave,
  onCancel,
}: {
  proposal: TransferProposal;
  busy: boolean;
  onSave: (qty: number) => void;
  onCancel: () => void;
}) {
  const [draft, setDraft] = useState(proposal.quantity);
  const inputId = `qty-${proposal.id}`;
  const valid = Number.isInteger(draft) && draft >= 1 && draft <= proposal.max_quantity;
  return (
    <form
      className="actions"
      onSubmit={(event) => {
        event.preventDefault();
        if (valid) onSave(draft);
      }}
    >
      <label htmlFor={inputId} className="sr-only">
        Quantity for {proposal.id} (1 to {proposal.max_quantity})
      </label>
      <input
        id={inputId}
        className="qty-input"
        type="number"
        min={1}
        max={proposal.max_quantity}
        value={draft}
        aria-invalid={!valid}
        aria-describedby={`${inputId}-hint`}
        onChange={(event) => setDraft(Number(event.target.value))}
      />
      <span id={`${inputId}-hint`} className="cell-sub">
        max {proposal.max_quantity}
      </span>
      <button type="submit" className="btn btn-primary btn-sm" disabled={busy || !valid}>
        Save quantity
      </button>
      <button type="button" className="btn btn-outline btn-sm" onClick={onCancel}>
        Cancel
      </button>
    </form>
  );
}

export interface ProposalCardProps {
  p: TransferProposal;
  busy: boolean;
  onAction: (id: string, action: TransferAction, qty?: number) => void;
  onInspect: (proposal: TransferProposal) => void;
}

/** One transfer proposal: route, impact metrics, constraint checks and approval actions. */
export function ProposalCard({ p, busy, onAction, onInspect }: ProposalCardProps) {
  const [editing, setEditing] = useState(false);
  const active = p.status !== "rejected";
  const headingId = `proposal-${p.id}`;

  return (
    <li className={`proposal-card status-${p.status}`}>
      <div className="proposal-top">
        <div>
          <div className="proposal-title">
            <span className="mono text-accent">{p.id}</span>
            <h3 id={headingId} className="card-title">
              {p.medicine_name}
            </h3>
            <span className={`badge badge-${p.status}`}>{p.status}</span>
            {p.expiry_units_rescued > 0 && (
              <span className="badge badge-surplus">
                Rescues {p.expiry_units_rescued} expiring {p.expiry_units_rescued === 1 ? "unit" : "units"}
              </span>
            )}
          </div>
          <p className="proposal-route">
            <span>{p.from_facility_name}</span>
            <ArrowRight size={14} aria-label="to" role="img" />
            <span>{p.to_facility_name}</span>
            <span className="cell-sub">
              batch <span className="mono">{p.batch_id}</span> · {p.distance_km} km · {p.transit_days}d
              transit
            </span>
          </p>
        </div>

        {editing ? (
          <QuantityEditor
            proposal={p}
            busy={busy}
            onSave={(qty) => {
              onAction(p.id, "update_qty", qty);
              setEditing(false);
            }}
            onCancel={() => setEditing(false)}
          />
        ) : (
          <div className="actions">
            <button
              type="button"
              className="btn btn-outline btn-sm"
              onClick={() => onInspect(p)}
              aria-label={`Why transfer ${p.id}? Open AI explanation`}
            >
              <Info size={14} /> Why?
            </button>
            {active && (
              <button
                type="button"
                className="btn btn-outline btn-sm"
                disabled={busy}
                onClick={() => setEditing(true)}
                aria-label={`Edit quantity of ${p.id}, currently ${p.quantity}`}
              >
                Edit ({p.quantity})
              </button>
            )}
            {p.status === "pending" && (
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={busy}
                onClick={() => onAction(p.id, "approve")}
                aria-label={`Approve transfer ${p.id}`}
              >
                <Check size={14} /> Approve
              </button>
            )}
            {active && (
              <button
                type="button"
                className="btn btn-success btn-sm"
                disabled={busy}
                onClick={() => onAction(p.id, "execute")}
                aria-label={`Execute transfer ${p.id}: simulate dispatch and update inventories`}
              >
                <Play size={13} /> Execute
              </button>
            )}
            {active && (
              <button
                type="button"
                className="btn btn-danger-outline btn-sm"
                disabled={busy}
                onClick={() => onAction(p.id, "reject")}
                aria-label={`Reject transfer ${p.id}`}
              >
                <X size={14} /> Reject
              </button>
            )}
          </div>
        )}
      </div>

      <dl className="metrics">
        <div className="metric">
          <dt>Quantity</dt>
          <dd className="tabular">{p.quantity} units</dd>
        </div>
        <div className="metric">
          <dt>Recipient cover</dt>
          <dd className="tabular">
            <span className="text-critical">{p.recipient_days_of_stock_before}d</span> →{" "}
            <span className="text-healthy">{p.recipient_days_of_stock_after}d</span>
          </dd>
        </div>
        <div className="metric">
          <dt>Donor cover</dt>
          <dd className="tabular">
            {p.donor_days_of_stock_before}d → {p.donor_days_of_stock_after}d
          </dd>
        </div>
        <div className="metric">
          <dt>Stockout prevented</dt>
          <dd className="tabular">+{p.stockout_days_prevented} days</dd>
        </div>
        <div className="metric">
          <dt>Confidence</dt>
          <dd className="tabular">{formatPercent(p.explanation.confidence_score)}</dd>
        </div>
      </dl>

      <p className="cell-sub">
        <strong>AI rationale:</strong> {p.explanation.why_summary}
      </p>

      <ul className="constraint-row" aria-label="Constraint checks">
        <ConstraintBadge
          ok={p.constraints.arrives_before_stockout}
          okText="Arrives before stockout"
          warnText="Expedite: arrives at stockout"
        />
        <ConstraintBadge
          ok={p.constraints.donor_buffer_ok}
          okText="Donor safety buffer intact"
          warnText="Uses donor buffer"
        />
        <ConstraintBadge
          ok={p.constraints.post_transit_shelf_life_ok}
          okText="Usable shelf life on arrival"
          warnText="Short shelf life"
        />
        <li className="badge badge-surplus">
          <Snowflake size={11} /> Route &amp; storage cleared
        </li>
      </ul>
    </li>
  );
}

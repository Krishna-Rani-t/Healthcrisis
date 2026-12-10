import { Truck } from "lucide-react";
import type { TransferAction, TransferProposal } from "../types/supply";
import { ProposalCard } from "./ProposalCard";

interface RedistributionBoardProps {
  proposals: TransferProposal[];
  actionLog: string[];
  busy: boolean;
  onAction: (id: string, action: TransferAction, qty?: number) => void;
  onInspect: (proposal: TransferProposal) => void;
}

export function RedistributionBoard({
  proposals,
  actionLog,
  busy,
  onAction,
  onInspect,
}: RedistributionBoardProps) {
  return (
    <div className="stack">
      <section className="card" aria-labelledby="redistribution-heading">
        <div className="card-header">
          <div>
            <h2 id="redistribution-heading" className="card-title">
              <Truck size={18} className="text-accent" /> Smart redistribution proposals
            </h2>
            <p className="card-subtitle">
              Donor safety floor, arrival before stockout, cold-chain continuity and usable shelf life are
              checked for every transfer. Authorised staff approve or execute.
            </p>
          </div>
        </div>
        <div className="card-body">
          {proposals.length === 0 ? (
            <p className="empty-state">
              No transfers are needed or feasible under the current constraints (gaps resolved or routes
              unavailable).
            </p>
          ) : (
            <ul className="proposal-list">
              {proposals.map((p) => (
                <ProposalCard key={p.id} p={p} busy={busy} onAction={onAction} onInspect={onInspect} />
              ))}
            </ul>
          )}
        </div>
      </section>

      {actionLog.length > 0 && (
        <section className="card" aria-labelledby="audit-heading">
          <div className="card-header">
            <h2 id="audit-heading" className="card-title">
              Approval &amp; dispatch audit log
            </h2>
          </div>
          <div className="card-body">
            <ol className="audit-log">
              {actionLog.map((entry, idx) => (
                <li key={`${idx}-${entry}`}>{entry}</li>
              ))}
            </ol>
          </div>
        </section>
      )}
    </div>
  );
}

export default RedistributionBoard;

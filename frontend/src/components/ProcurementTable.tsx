import { Check, Info, ShoppingCart, X } from "lucide-react";
import { formatCurrency } from "../lib/format";
import type { ProcurementAction, ProcurementRecommendation } from "../types/supply";

interface ProcurementTableProps {
  recommendations: ProcurementRecommendation[];
  busy: boolean;
  onAction: (id: string, action: ProcurementAction) => void;
  onInspect: (rec: ProcurementRecommendation) => void;
}

export function ProcurementTable({ recommendations, busy, onAction, onInspect }: ProcurementTableProps) {
  return (
    <section className="card" aria-labelledby="procurement-heading">
      <div className="card-header">
        <div>
          <h2 id="procurement-heading" className="card-title">
            <ShoppingCart size={18} className="text-accent" /> Net-aware procurement plan
          </h2>
          <p className="card-subtitle">
            Purchase orders account for inbound and outbound transfers, stock that will expire unused, demand
            trend and supplier lead time.
          </p>
        </div>
      </div>
      <div className="table-wrap">
        <table className="data-table">
          <caption className="sr-only">Recommended purchase orders, most urgent first.</caption>
          <thead>
            <tr>
              <th scope="col">PO / urgency</th>
              <th scope="col">Facility</th>
              <th scope="col">Medicine</th>
              <th scope="col">Net stock breakdown</th>
              <th scope="col">Lead time</th>
              <th scope="col">Order qty</th>
              <th scope="col">Est. cost</th>
              <th scope="col">Status</th>
              <th scope="col">Actions</th>
            </tr>
          </thead>
          <tbody>
            {recommendations.length === 0 ? (
              <tr>
                <td colSpan={9} className="empty-state">
                  Network redistribution covers every reorder point: no purchase orders needed.
                </td>
              </tr>
            ) : (
              recommendations.map((po) => (
                <tr key={po.id}>
                  <td>
                    <div className="mono">{po.id}</div>
                    <span className={`badge badge-${po.urgency}`}>{po.urgency}</span>
                  </td>
                  <td>{po.facility_name}</td>
                  <td>{po.medicine_name}</td>
                  <td className="tabular cell-sub">
                    <div>
                      On hand: <strong>{po.current_on_hand}</strong>
                    </div>
                    <div className="text-healthy">Inbound: +{po.inbound_transfer_units}</div>
                    {po.outbound_transfer_units > 0 && (
                      <div className="text-accent">Outbound: −{po.outbound_transfer_units}</div>
                    )}
                    {po.expiring_unusable_units > 0 && (
                      <div className="text-critical">Expiring unused: −{po.expiring_unusable_units}</div>
                    )}
                  </td>
                  <td className="tabular">
                    {po.lead_time_days} days
                    <div className="cell-sub">
                      {po.order_by_day === 0 ? "Order today" : `Order within ${po.order_by_day}d`}
                    </div>
                  </td>
                  <td className="tabular">
                    <strong>{po.recommended_order_qty}</strong>
                  </td>
                  <td className="tabular">{formatCurrency(po.estimated_cost)}</td>
                  <td>
                    <span className={`badge badge-${po.status}`}>{po.status}</span>
                  </td>
                  <td>
                    <div className="actions">
                      <button
                        type="button"
                        className="btn btn-outline btn-sm btn-icon"
                        onClick={() => onInspect(po)}
                        aria-label={`Why order ${po.id}? Open AI explanation`}
                      >
                        <Info size={14} />
                      </button>
                      {po.status === "pending" && (
                        <>
                          <button
                            type="button"
                            className="btn btn-primary btn-sm"
                            disabled={busy}
                            onClick={() => onAction(po.id, "approve")}
                            aria-label={`Approve purchase order ${po.id}`}
                          >
                            <Check size={13} /> Approve
                          </button>
                          <button
                            type="button"
                            className="btn btn-danger-outline btn-sm btn-icon"
                            disabled={busy}
                            onClick={() => onAction(po.id, "reject")}
                            aria-label={`Reject purchase order ${po.id}`}
                          >
                            <X size={14} />
                          </button>
                        </>
                      )}
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export default ProcurementTable;

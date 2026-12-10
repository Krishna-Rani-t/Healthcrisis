import { Clock } from "lucide-react";
import { formatCurrency } from "../lib/format";
import type { ExpiryRiskItem } from "../types/supply";

export function ExpiryWatchlist({ items }: { items: ExpiryRiskItem[] }) {
  return (
    <section className="card" aria-labelledby="expiry-heading">
      <div className="card-header">
        <div>
          <h2 id="expiry-heading" className="card-title">
            <Clock size={18} className="text-high" /> Batch-level expiry intelligence (FEFO)
          </h2>
          <p className="card-subtitle">
            First-expired-first-out simulation shows exactly how many units of each batch local demand cannot
            use before expiry.
          </p>
        </div>
      </div>
      <div className="table-wrap">
        <table className="data-table">
          <caption className="sr-only">Batches at risk of expiry, most urgent first.</caption>
          <thead>
            <tr>
              <th scope="col">Severity</th>
              <th scope="col">Batch / facility</th>
              <th scope="col">Medicine</th>
              <th scope="col">Expires in</th>
              <th scope="col">Batch qty</th>
              <th scope="col">Used locally vs surplus</th>
              <th scope="col">Value at risk</th>
              <th scope="col">Recommended action</th>
            </tr>
          </thead>
          <tbody>
            {items.length === 0 ? (
              <tr>
                <td colSpan={8} className="empty-state">
                  No batches inside the expiry window.
                </td>
              </tr>
            ) : (
              items.map((item) => {
                const used = item.projected_local_consumption_before_expiry;
                const usedPct =
                  item.quantity > 0 ? Math.min(100, Math.round((used / item.quantity) * 100)) : 100;
                return (
                  <tr key={`${item.facility_id}-${item.batch_id}`}>
                    <td>
                      <span className={`badge badge-${item.severity}`}>{item.severity}</span>
                    </td>
                    <td>
                      <span className="mono">{item.batch_id}</span>
                      <div className="cell-sub">{item.facility_name}</div>
                    </td>
                    <td>{item.medicine_name}</td>
                    <td className={`tabular ${item.days_until_expiry <= 18 ? "text-critical" : "text-high"}`}>
                      {item.days_until_expiry} days
                    </td>
                    <td className="tabular">{item.quantity}</td>
                    <td className="col-usage">
                      <div className="matrix-cell-row cell-sub">
                        <span className="text-healthy">Used: {used}</span>
                        <span className={item.unconsumable_surplus_units > 0 ? "text-critical" : undefined}>
                          Surplus: {item.unconsumable_surplus_units}
                        </span>
                      </div>
                      <div
                        className="usage-bar"
                        role="img"
                        aria-label={`${usedPct}% of the batch will be used before expiry`}
                      >
                        <span style={{ width: `${usedPct}%` }} />
                      </div>
                    </td>
                    <td className={`tabular ${item.waste_value_at_risk > 0 ? "text-critical" : ""}`}>
                      {formatCurrency(item.waste_value_at_risk)}
                    </td>
                    <td className="cell-sub col-action">{item.recommended_action}</td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export default ExpiryWatchlist;

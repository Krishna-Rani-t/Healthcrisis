import { Snowflake, TrendingUp } from "lucide-react";
import { memo, useMemo } from "react";
import { RISK_LABEL, formatDays } from "../lib/format";
import type { FacilityHealthSummary, Medicine, StockForecast } from "../types/supply";

interface InventoryMatrixProps {
  facilities: FacilityHealthSummary[];
  medicines: Medicine[];
  forecasts: StockForecast[];
  selectedFacilityId: string | null;
  onSelectForecast: (forecast: StockForecast) => void;
}

const pairKey = (facilityId: string, medicineId: string) => `${facilityId}::${medicineId}`;

export const InventoryMatrix = memo(function InventoryMatrix({
  facilities,
  medicines,
  forecasts,
  selectedFacilityId,
  onSelectForecast,
}: InventoryMatrixProps) {
  const forecastByPair = useMemo(
    () => new Map(forecasts.map((f) => [pairKey(f.facility_id, f.medicine_id), f])),
    [forecasts],
  );
  const visible = selectedFacilityId
    ? facilities.filter((f) => f.facility_id === selectedFacilityId)
    : facilities;

  return (
    <section className="card" aria-labelledby="matrix-heading">
      <div className="card-header">
        <div>
          <h2 id="matrix-heading" className="card-title">
            Inventory &amp; coverage matrix
          </h2>
          <p className="card-subtitle">
            Select any cell for the AI demand forecast, depletion curve and causal explanation.
          </p>
        </div>
      </div>
      <div className="table-wrap">
        <table className="data-table">
          <caption className="sr-only">
            Units on hand and days of stock for each medicine at each facility, with risk level.
          </caption>
          <thead>
            <tr>
              <th scope="col">Medicine</th>
              {visible.map((f) => (
                <th scope="col" key={f.facility_id}>
                  {f.facility_name}
                  <span className="th-sub">
                    Lead time {f.lead_time_days}d · {f.facility_type}
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {medicines.map((med) => (
              <tr key={med.id}>
                <th scope="row">
                  <span className="proposal-title">
                    {med.name}
                    {med.cold_chain_required && (
                      <Snowflake
                        size={13}
                        className="text-accent"
                        role="img"
                        aria-label="Cold-chain (2–8°C) required"
                      />
                    )}
                  </span>
                  <span className="cell-sub">
                    {med.category} · {med.criticality}
                  </span>
                </th>
                {visible.map((fac) => {
                  const fc = forecastByPair.get(pairKey(fac.facility_id, med.id));
                  if (!fc) {
                    return (
                      <td key={fac.facility_id} className="cell-sub">
                        Not stocked
                      </td>
                    );
                  }
                  const label =
                    `${fc.medicine_name} at ${fc.facility_name}: ${fc.on_hand_units} units, ` +
                    `${fc.days_of_stock} days of stock, ${RISK_LABEL[fc.risk_level]}. Open AI explanation.`;
                  return (
                    <td key={fac.facility_id}>
                      <button
                        type="button"
                        className={`matrix-cell risk-${fc.risk_level}`}
                        onClick={() => onSelectForecast(fc)}
                        aria-label={label}
                      >
                        <span className="matrix-cell-row">
                          <span className="matrix-units tabular">{fc.on_hand_units}</span>
                          <span className={`badge badge-${fc.risk_level}`}>
                            {formatDays(fc.days_of_stock)}
                          </span>
                        </span>
                        <span className="matrix-cell-row matrix-meta tabular">
                          <span>{fc.forecast_daily_demand}/day</span>
                          {fc.surge_detected && (
                            <span className="text-critical">
                              <TrendingUp size={11} /> {fc.trend_pct > 0 ? `+${fc.trend_pct}%` : "surge"}
                            </span>
                          )}
                        </span>
                        {fc.expiring_soon_units > 0 && (
                          <span className="matrix-meta text-high">
                            {fc.expiring_soon_units} expiring soon
                          </span>
                        )}
                      </button>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
});

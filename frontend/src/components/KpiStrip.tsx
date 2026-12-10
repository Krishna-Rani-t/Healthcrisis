import { AlertTriangle, ArrowRightLeft, Clock, ShieldCheck, ShoppingCart } from "lucide-react";
import { memo, type ReactNode } from "react";
import { formatCurrency, formatNumber } from "../lib/format";
import type { NetworkKPIs } from "../types/supply";

interface KpiCardProps {
  label: string;
  icon: ReactNode;
  value: string;
  sub: string;
  tone?: "critical" | "healthy" | "high" | "accent";
}

function KpiCard({ label, icon, value, sub, tone }: KpiCardProps) {
  return (
    <li className="kpi-card">
      <div className="kpi-top">
        <span>{label}</span>
        {icon}
      </div>
      <div className={`kpi-value tabular ${tone ? `text-${tone}` : ""}`}>{value}</div>
      <div className="kpi-sub tabular">{sub}</div>
    </li>
  );
}

export const KpiStrip = memo(function KpiStrip({ kpis }: { kpis: NetworkKPIs }) {
  const hasCritical = kpis.critical_stockout_risks > 0;
  const resilient = kpis.network_resilience_score >= 80;
  return (
    <section aria-labelledby="kpi-heading">
      <h2 id="kpi-heading" className="sr-only">
        Network key indicators
      </h2>
      <ul className="kpi-grid">
        <KpiCard
          label="Stockout alerts"
          icon={<AlertTriangle size={16} />}
          value={`${kpis.critical_stockout_risks} critical`}
          sub={`${kpis.high_stockout_risks} more below supplier lead time`}
          tone={hasCritical ? "critical" : "healthy"}
        />
        <KpiCard
          label="Expiry exposure"
          icon={<Clock size={16} />}
          value={`${formatNumber(kpis.total_units_at_expiry_risk)} units`}
          sub={`${formatCurrency(kpis.total_waste_value_at_risk)} would expire unused`}
          tone="high"
        />
        <KpiCard
          label="Redistribution"
          icon={<ArrowRightLeft size={16} />}
          value={`${formatNumber(kpis.proposed_transfer_units)} units`}
          sub={`Rescues ${kpis.expiry_units_rescued_by_transfers} expiring · covers ${kpis.stockout_alerts_resolved_by_transfers} shortages`}
          tone="accent"
        />
        <KpiCard
          label="Procurement plan"
          icon={<ShoppingCart size={16} />}
          value={formatCurrency(kpis.recommended_procurement_cost)}
          sub={`${formatNumber(kpis.recommended_procurement_units)} net units on purchase orders`}
        />
        <KpiCard
          label="Network resilience"
          icon={<ShieldCheck size={16} />}
          value={`${kpis.network_resilience_score}%`}
          sub="Service continuity after proposed transfers"
          tone={resilient ? "healthy" : "high"}
        />
      </ul>
    </section>
  );
});

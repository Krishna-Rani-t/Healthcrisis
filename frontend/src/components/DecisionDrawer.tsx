import { BrainCircuit, CheckCircle2, X } from "lucide-react";
import { useCallback, useId, useRef } from "react";
import { useFocusTrap } from "../hooks/useFocusTrap";
import { formatPercent } from "../lib/format";
import type { DecisionExplanation, StockForecast } from "../types/supply";

export interface DecisionDrawerProps {
  title: string;
  subtitle: string;
  explanation: DecisionExplanation;
  forecast?: StockForecast | null;
  onClose: () => void;
}

const CHART_W = 440;
const CHART_H = 110;

function DepletionChart({ forecast }: { forecast: StockForecast }) {
  const points = [forecast.on_hand_units, ...forecast.projected_series];
  const max = Math.max(10, ...points, forecast.safety_stock_units * 1.2);
  const stepX = CHART_W / (points.length - 1);
  const y = (v: number) => CHART_H - (v / max) * (CHART_H - 14) - 6;
  const coords = points.map((v, i) => `${(i * stepX).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const stockoutDay = forecast.predicted_stockout_day;
  const summary =
    `Stock falls from ${forecast.on_hand_units} units today to ` +
    `${points[points.length - 1] ?? 0} units by day 14` +
    (stockoutDay !== null && stockoutDay <= 14 ? `, running out around day ${stockoutDay}` : "") +
    `. Safety buffer is ${forecast.safety_stock_units} units; supplier lead time ${forecast.lead_time_days} days.`;

  return (
    <svg viewBox={`0 0 ${CHART_W} ${CHART_H}`} role="img" aria-label={summary} className="depletion-chart">
      <line
        x1={0}
        y1={y(forecast.safety_stock_units)}
        x2={CHART_W}
        y2={y(forecast.safety_stock_units)}
        stroke="#b45309"
        strokeDasharray="4 4"
        strokeWidth={1.5}
      />
      {forecast.lead_time_days <= 14 && (
        <line
          x1={forecast.lead_time_days * stepX}
          y1={0}
          x2={forecast.lead_time_days * stepX}
          y2={CHART_H}
          stroke="#be123c"
          strokeDasharray="3 3"
          strokeWidth={1.3}
        />
      )}
      <polyline fill="none" stroke="#0369a1" strokeWidth={2.5} points={coords} />
      {points.map((v, i) => (
        <circle key={i} cx={i * stepX} cy={y(v)} r={2.8} fill={v <= 0 ? "#be123c" : "#0369a1"} />
      ))}
    </svg>
  );
}

function DemandBars({ series }: { series: number[] }) {
  const max = Math.max(1, ...series);
  const recentFrom = series.length - 4;
  return (
    <div
      className="bars"
      role="img"
      aria-label={`Daily consumption over the last ${series.length} days: ${series.join(", ")} units.`}
    >
      {series.map((v, idx) => (
        <span
          key={idx}
          className={idx >= recentFrom ? "recent" : undefined}
          style={{ height: `${Math.max(8, Math.round((v / max) * 100))}%` }}
        />
      ))}
    </div>
  );
}

/** Accessible side drawer (modal dialog) explaining one AI decision. */
export function DecisionDrawer({ title, subtitle, explanation, forecast, onClose }: DecisionDrawerProps) {
  const dialogRef = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const descId = useId();
  const close = useCallback(() => onClose(), [onClose]);
  useFocusTrap(dialogRef, close);

  return (
    <div
      className="drawer-backdrop"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) close();
      }}
    >
      <div
        ref={dialogRef}
        className="drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={descId}
        tabIndex={-1}
      >
        <div className="drawer-header">
          <div>
            <p className="section-eyebrow">
              <BrainCircuit size={14} /> AI decision intelligence
            </p>
            <h2 id={titleId} className="card-title">
              {title}
            </h2>
            <p className="card-subtitle">{subtitle}</p>
          </div>
          <button
            type="button"
            className="btn btn-outline btn-sm btn-icon"
            onClick={close}
            aria-label="Close"
          >
            <X size={16} />
          </button>
        </div>

        <div className="drawer-body">
          <div className="explain-box" id={descId}>
            <h3 className="card-title">{explanation.headline}</h3>
            <p className="cell-sub">{explanation.why_summary}</p>
            <p className="cell-sub text-accent">
              <strong>Decision confidence: {formatPercent(explanation.confidence_score)}</strong>
            </p>
          </div>

          {forecast && (
            <>
              <dl className="metrics">
                <div className="metric">
                  <dt>On hand</dt>
                  <dd className="tabular">{forecast.on_hand_units} units</dd>
                </div>
                <div className="metric">
                  <dt>Forecast use</dt>
                  <dd className="tabular">{forecast.forecast_daily_demand}/day</dd>
                </div>
                <div className="metric">
                  <dt>Days of stock</dt>
                  <dd className="tabular">{forecast.days_of_stock}d</dd>
                </div>
                <div className="metric">
                  <dt>Lead time</dt>
                  <dd className="tabular">{forecast.lead_time_days}d</dd>
                </div>
                <div className="metric">
                  <dt>Model error (MAPE)</dt>
                  <dd className="tabular">{forecast.forecast_mape_pct.toFixed(1)}%</dd>
                </div>
              </dl>

              <div className="chart-box">
                <h3 className="chart-title">14-day projected stock depletion</h3>
                <DepletionChart forecast={forecast} />
                <div className="chart-caption">
                  <span>Today ({forecast.on_hand_units})</span>
                  <span className="text-high">Safety buffer {forecast.safety_stock_units}</span>
                  <span>Day 14 ({forecast.projected_series[forecast.projected_series.length - 1] ?? 0})</span>
                </div>
              </div>

              <div className="chart-box">
                <h3 className="chart-title">Daily consumption, last 14 days (recent days highlighted)</h3>
                <DemandBars series={forecast.historical_series} />
              </div>
            </>
          )}

          <div>
            <h3 className="chart-title">Causal factors</h3>
            <ul className="brief-list">
              {explanation.causal_factors.map((factor) => (
                <li key={factor}>{factor}</li>
              ))}
            </ul>
          </div>

          <div className="recommendation">
            <CheckCircle2 size={16} className="text-healthy" />
            <p className="cell-sub">
              <strong>Recommended action:</strong> {explanation.recommended_action}
            </p>
          </div>
          <p className="impact">
            <strong>Expected impact:</strong> {explanation.expected_impact}
          </p>
        </div>
      </div>
    </div>
  );
}

export default DecisionDrawer;

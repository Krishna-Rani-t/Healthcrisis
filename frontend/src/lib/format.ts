import type { RiskLevel } from "../types/supply";

const currencyFormatter = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 0,
});
const numberFormatter = new Intl.NumberFormat("en-US");

export function formatCurrency(value: number): string {
  return currencyFormatter.format(value);
}

export function formatNumber(value: number): string {
  return numberFormatter.format(value);
}

export function formatDays(days: number): string {
  return `${days.toFixed(1)}d`;
}

export function formatPercent(fraction: number): string {
  return `${Math.round(fraction * 100)}%`;
}

export const RISK_LABEL: Record<RiskLevel, string> = {
  critical: "Critical",
  high: "High risk",
  moderate: "Watch",
  healthy: "Healthy",
  surplus: "Surplus",
};

/** Shorten long facility names for compact chips: drops parentheticals and truncates. */
export function shortName(name: string, max = 18): string {
  const base = name.replace(/\s*\([^)]*\)/g, "").trim();
  return base.length > max ? `${base.slice(0, max - 1)}…` : base;
}

/** Map normalised (0-100) coordinates onto the SVG network canvas. */
export function toCanvas(x: number, y: number): { cx: number; cy: number } {
  return { cx: (x / 100) * 560 + 40, cy: (y / 100) * 290 + 35 };
}

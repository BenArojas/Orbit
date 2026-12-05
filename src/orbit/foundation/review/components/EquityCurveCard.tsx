import { useState } from "react";
import { Button } from "@ui-sdk/react/button";
import type { EquityPoint } from "@/types/review";

const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });

function buildPolyline(values: number[], width: number, height: number, pad: number): string {
  const min = Math.min(0, ...values);
  const max = Math.max(0, ...values);
  const span = max - min || 1;
  const step = values.length > 1 ? (width - pad * 2) / (values.length - 1) : 0;
  return values.map((val, idx) => {
    const x = pad + idx * step;
    const y = height - pad - ((val - min) / span) * (height - pad * 2);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(" ");
}

function zeroLineY(values: number[], height: number, pad: number): number {
  const min = Math.min(0, ...values);
  const max = Math.max(0, ...values);
  const span = max - min || 1;
  return height - pad - ((0 - min) / span) * (height - pad * 2);
}

export function EquityCurveCard({ points }: { points: readonly EquityPoint[] }) {
  const [unit, setUnit] = useState<"usd" | "r">("usd");
  if (!points.length) return null;
  const hasR = points.some((p) => p.cumulative_r !== null);
  const activeUnit = unit === "r" && hasR ? "r" : "usd";
  const values = [0, ...points.map((p) => Number(activeUnit === "r" ? (p.cumulative_r ?? 0) : p.cumulative_usd))];
  const latest = values[values.length - 1];
  const polyline = buildPolyline(values, 640, 160, 14);
  const zeroY = zeroLineY(values, 160, 14);

  return <section className="foundation-card review-sheet" aria-label="Equity curve">
    <header className="review-sheet-header">
      <div>
        <h2>Equity curve</h2>
        <span>Cumulative closed results: {activeUnit === "r" ? `${latest.toFixed(2)} R` : usd.format(latest)}</span>
      </div>
      {hasR && <div className="review-toolbar">
        <Button type="button" aria-pressed={activeUnit === "usd"} onClick={() => setUnit("usd")}>USD</Button>
        <Button type="button" aria-pressed={activeUnit === "r"} onClick={() => setUnit("r")}>Risk units (R)</Button>
      </div>}
    </header>
    <div className="review-curve-wrap">
      <svg viewBox="0 0 640 160" role="img" aria-label={`Equity curve in ${activeUnit === "r" ? "R" : "USD"}`} className="review-curve-svg">
        <line x1="14" y1={zeroY} x2="626" y2={zeroY} stroke="var(--edge)" strokeDasharray="4 4" />
        <polyline fill="none" stroke={latest >= 0 ? "var(--up)" : "var(--down)"} strokeWidth="2.5" points={polyline} />
      </svg>
    </div>
  </section>;
}

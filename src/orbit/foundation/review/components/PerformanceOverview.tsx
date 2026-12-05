import { Download } from "lucide-react";
import { Button } from "@ui-sdk/react/button";
import type { PerformanceSummary } from "@/types/review";
import { TermHint } from "../../components/TermHint";

const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const pct = new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: 1 });

function formatProfitFactor(summary: PerformanceSummary): string {
  if (summary.profit_factor_status === "no_losses") return "No losses yet";
  if (summary.profit_factor === null) return "Unavailable";
  return `${summary.profit_factor}x`;
}

function formatSlippage(summary: PerformanceSummary): string {
  if (summary.avg_slippage_cents === null) return "Unavailable";
  const c = Number(summary.avg_slippage_cents);
  const sign = c > 0 ? "+" : "";
  const rPart = summary.avg_slippage_r !== null ? ` (${Number(summary.avg_slippage_r) > 0 ? "+" : ""}${summary.avg_slippage_r} R)` : "";
  return `${sign}${c.toFixed(1)}c${rPart}`;
}

export function PerformanceOverview({
  summary,
  onExport,
  onDebrief,
  exporting,
}: {
  summary: PerformanceSummary;
  onExport: (format: "csv" | "json") => void;
  onDebrief?: () => void;
  exporting: boolean;
}) {
  const expectancy = summary.expectancy_usd === null
    ? "Unavailable"
    : `${usd.format(Number(summary.expectancy_usd))}${summary.expectancy_r !== null ? ` (${summary.expectancy_r} R)` : ""}`;
  const drawdown = `${usd.format(Number(summary.max_drawdown_usd))}${summary.max_drawdown_r !== null ? ` (${summary.max_drawdown_r} R)` : ""}`;

  return <section className="foundation-card review-sheet" aria-label="Performance overview">
    <header className="review-sheet-header">
      <div>
        <h2>Performance overview</h2>
        <span>{summary.closed_trades} verified closed {summary.closed_trades === 1 ? "trade" : "trades"} · {summary.win_rate ? `${pct.format(Number(summary.win_rate))} wins` : "no win rate yet"}</span>
      </div>
      <div className="review-toolbar">
        {onDebrief && <Button type="button" onClick={onDebrief}>EOD Debrief</Button>}
        <Button type="button" disabled={exporting} onClick={() => onExport("csv")}><Download size={14} aria-hidden="true" /> Export CSV</Button>
        <Button type="button" disabled={exporting} onClick={() => onExport("json")}><Download size={14} aria-hidden="true" /> Export JSON</Button>
      </div>
    </header>
    <dl className="review-kpi-grid">
      <div><dt>Net realized</dt><dd className="review-number">{usd.format(Number(summary.net_realized_usd))}</dd></div>
      <div><dt><TermHint term="profit_factor" /></dt><dd className="review-number">{formatProfitFactor(summary)}</dd></div>
      <div><dt><TermHint term="expectancy" /></dt><dd className="review-number">{expectancy}</dd></div>
      <div><dt><TermHint term="max_drawdown" /></dt><dd className="review-number">{drawdown}</dd></div>
      <div><dt><TermHint term="entry_slippage" /></dt><dd className="review-number">{formatSlippage(summary)}</dd></div>
    </dl>
  </section>;
}

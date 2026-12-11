import { Button } from "@ui-sdk/react/button";
import { Link } from "react-router-dom";
import { chartCandleLabel, type ChartTimeframe } from "@/types/chartTimeframe";

export type ChartUnavailableReason = "loading" | "disconnected" | "connection-unavailable" | "history-unavailable" | "renderer-unavailable";

function ChartLoading({ timeframe }: { timeframe: ChartTimeframe }) {
  return <section className="chart-empty-plot chart-loading" aria-label="Chart status">
    <div className="chart-loading-grid" aria-hidden="true" />
    <div className="chart-loading-ticks" aria-hidden="true">{Array.from({ length: 6 }, (_, index) => <span key={index} />)}</div>
    <p role="status" className="chart-loading-status">Loading {chartCandleLabel(timeframe)} candles…</p>
  </section>;
}

export function ChartUnavailable({ symbol, timeframe, reason, onRetry }: {
  symbol: string;
  timeframe: ChartTimeframe;
  reason: ChartUnavailableReason;
  onRetry?: () => void;
}) {
  if (reason === "loading") return <ChartLoading timeframe={timeframe} />;
  const broker = reason === "disconnected" || reason === "connection-unavailable";
  const title = reason === "disconnected" ? `Connect IBKR to load the ${symbol} chart`
    : reason === "connection-unavailable" ? "Broker connection unavailable" : "Chart couldn’t open";
  return <section className="chart-empty-plot chart-unavailable" aria-label="Chart status">
    <div role="status"><h3>{title}</h3>
      {broker && <p>Check the paper broker connection. The chart will reload when the connection returns.</p>}
      {!broker && <p>Retry {symbol} or choose another timeframe.</p>}
    </div>
    {broker ? <Link className="chart-recovery-link" to="/settings#paper-broker">Paper broker settings</Link>
      : onRetry && <Button type="button" className="ideas-primary" onClick={onRetry}>Retry chart</Button>}
  </section>;
}

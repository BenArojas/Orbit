import { Button } from "@ui-sdk/react/button";
import { ChartNoAxesCombined, Unplug } from "lucide-react";
import { Link } from "react-router-dom";

export function ChartUnavailable({ symbol, reason, onRetry }: {
  symbol: string;
  reason: "loading" | "disconnected" | "connection-unavailable" | "history-unavailable";
  onRetry?: () => void;
}) {
  const broker = reason === "disconnected" || reason === "connection-unavailable";
  const title = reason === "disconnected" ? `Connect IBKR to load the ${symbol} chart`
    : reason === "connection-unavailable" ? "Broker connection unavailable"
    : reason === "loading" ? `Loading ${symbol} chart…` : "Chart history unavailable";
  return <section className="chart-unavailable" aria-label="Chart status">
    <span className="chart-unavailable-icon">{broker ? <Unplug size={20} aria-hidden="true" /> : <ChartNoAxesCombined size={20} aria-hidden="true" />}</span>
    <div role="status"><h3>{title}</h3>
      {broker && <p>Check the paper broker connection. The chart will reload when the connection returns.</p>}
      {reason === "history-unavailable" && <p>Retry or choose another timeframe.</p>}
    </div>
    {broker ? <Link className="chart-recovery-link" to="/settings#paper-broker">Paper broker settings</Link>
      : onRetry && <Button type="button" onClick={onRetry}>Retry chart updates</Button>}
  </section>;
}

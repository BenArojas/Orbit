import { fmtMoney, type LiveSnapshot } from "./api";
import { holdingMoney, holdingNumber } from "./holdingsDisplay";

export function AccountStrip({ acct, covered = true, uncovered = false, protectionUpdating = false, refreshing = false }: {
  acct: LiveSnapshot["account_summary"]; covered?: boolean; uncovered?: boolean; protectionUpdating?: boolean;
  refreshing?: boolean;
}) {
  const today = holdingNumber(acct.day_pnl);
  const tone = today == null || today === 0 ? undefined : today > 0 ? "live-up" : "live-down";
  const openRisk = covered ? acct.total_open_risk_at_stops ?? null : null;
  const openRiskPct = acct.total_open_risk_pct;
  return <section className="holdings-account-totals" aria-label="Account totals">
    <h3>Account totals <small>All account positions, including Orbit trades</small></h3>
    <div className="live-acct-strip live-mono">
    <div><span>Account value</span><strong>{fmtMoney(acct.account_value)}</strong></div>
    <div><span>Invested</span><strong>{fmtMoney(acct.invested)}</strong></div>
    <div><span>Cash</span><strong>{fmtMoney(acct.cash)}</strong></div>
    <div><span>Buying power</span><strong>{fmtMoney(acct.buying_power)}</strong></div>
    <div title="Total dollar risk across all active protective stops and defined-risk options.">
      <span>{uncovered ? "Risk at covered stops" : "Open risk at stops"}</span>
      <strong className={protectionUpdating ? "live-account-pending" : undefined}>
        {protectionUpdating ? "Pending update" : fmtMoney(openRisk)}
        {!protectionUpdating && openRisk != null && openRiskPct != null ? ` (${openRiskPct.toFixed(2)}%)` : ""}
      </strong>
    </div>
    <div>
      <span>Today</span>
      <strong className={tone}>{today == null && refreshing ? "Updating…" : holdingMoney(today, true)}</strong>
    </div>
    </div>
  </section>;
}

import { fmtMoney, fmtSignedMoney, type LiveSnapshot } from "./api";

export function AccountStrip({ acct }: { acct: LiveSnapshot["account_summary"] }) {
  const openRisk = acct.total_open_risk_at_stops ?? "0.00";
  const openRiskPct = acct.total_open_risk_pct;
  return <div className="live-acct-strip live-mono" aria-label="Account summary">
    <div><span>Account value</span><strong>{fmtMoney(acct.account_value)}</strong></div>
    <div><span>Invested</span><strong>{fmtMoney(acct.invested)}</strong></div>
    <div><span>Cash</span><strong>{fmtMoney(acct.cash)}</strong></div>
    <div><span>Buying power</span><strong>{fmtMoney(acct.buying_power)}</strong></div>
    <div title="Total dollar risk across all active protective stops and defined-risk options.">
      <span>Open risk at stops</span>
      <strong>
        {fmtMoney(openRisk)}
        {openRiskPct != null ? ` (${openRiskPct.toFixed(2)}%)` : ""}
      </strong>
    </div>
    <div>
      <span>Today</span>
      <strong className={Number(acct.day_pnl ?? "0") >= 0 ? "live-up" : "live-down"}>{fmtSignedMoney(acct.day_pnl)}</strong>
    </div>
  </div>;
}

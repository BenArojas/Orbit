import { fmtMoney, fmtSignedMoney, type LiveSnapshot } from "./api";

export function AccountStrip({ acct }: { acct: LiveSnapshot["account_summary"] }) {
  return <div className="live-acct-strip live-mono" aria-label="Account summary">
    <div><span>Account value</span><strong>{fmtMoney(acct.account_value)}</strong></div>
    <div><span>Invested</span><strong>{fmtMoney(acct.invested)}</strong></div>
    <div><span>Cash</span><strong>{fmtMoney(acct.cash)}</strong></div>
    <div><span>Buying power</span><strong>{fmtMoney(acct.buying_power)}</strong></div>
    <div>
      <span>Today</span>
      <strong className={Number(acct.day_pnl ?? "0") >= 0 ? "live-up" : "live-down"}>{fmtSignedMoney(acct.day_pnl)}</strong>
    </div>
  </div>;
}

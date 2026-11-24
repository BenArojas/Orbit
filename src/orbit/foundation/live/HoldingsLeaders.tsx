import { Button } from "@ui-sdk/react/button";
import { fmtMoney, fmtSignedMoney, type LiveHolding } from "./api";
import { pctLabel, type LeaderSort } from "./holdingsDisplay";

export function HoldingsLeaders({ sort, setSort, sortedLeaders }: {
  sort: LeaderSort;
  setSort: (sort: LeaderSort) => void;
  sortedLeaders: LiveHolding[];
}) {
  return <div aria-label="Holdings leaders">
    <div className="live-header">
      <span>Ranked by</span>
      <div className="live-seg" role="group" aria-label="Sort holdings leaders">
        {(["pct", "gain", "size"] as const).map((key) => (
          <Button key={key} aria-pressed={sort === key} onClick={() => setSort(key)}>
            {key === "pct" ? "% gain" : key === "gain" ? "$ gain" : "Size"}
          </Button>
        ))}
      </div>
    </div>
    {sortedLeaders.length === 0 ? <p>No holdings to rank.</p> : (
      <div className="live-podium">
        {sortedLeaders.slice(0, 3).map((h, i) => (
          <div key={h.conid} className="live-podium-card">
            <div className="live-mono">#{i + 1}</div>
            <strong>{h.label}</strong> {h.is_option && <span className="live-opt-badge">Option</span>}
            <div className={`live-mono ${Number(h.unrealized_pnl ?? "0") >= 0 ? "live-up" : "live-down"}`} style={{ fontSize: 18, fontWeight: 700, marginTop: 4 }}>
              {sort === "pct" ? pctLabel(h.unrealized_pct) : sort === "gain" ? fmtSignedMoney(h.unrealized_pnl) : fmtMoney(h.market_value)}
            </div>
            <div className="live-mono">{fmtMoney(h.market_value)}</div>
          </div>
        ))}
      </div>
    )}
  </div>;
}

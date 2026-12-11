import { useState } from "react";
import { Button } from "@ui-sdk/react/button";
import type { HoldingPnlPeriod, HoldingPnlRow } from "@/types/holdingsAnalytics";
import type { LiveHolding } from "./api";
import { HoldingSideBadge } from "./HoldingSideBadge";
import { groupHoldingPnl, holdingMoney, holdingSide } from "./holdingsDisplay";

const periods = [["today", "Today"], ["unrealized", "Unrealized"]] as const;

function DriverGroup({ label, rows, tone }: {
  label: string; rows: HoldingPnlRow[]; tone?: "up" | "down";
}) {
  if (!rows.length) return null;
  return <div className="live-table-wrap">
    <table className="live-table holding-driver-table">
      <caption>{label}</caption>
      <thead><tr>
        <th scope="col">Ticker</th><th scope="col">Side</th><th scope="col" className="num">P&amp;L</th>
      </tr></thead>
      <tbody>{rows.map(({ holding, value }) => <tr key={holding.conid}>
        <th scope="row">{holding.label}</th>
        <td><HoldingSideBadge side={holdingSide(holding.quantity)} /></td>
        <td className={`num live-mono${tone ? ` live-${tone}` : ""}`}>{holdingMoney(value, true)}</td>
      </tr>)}</tbody>
    </table>
  </div>;
}

export function HoldingsPnlDrivers({ holdings }: { holdings: readonly LiveHolding[] }) {
  const [period, setPeriod] = useState<HoldingPnlPeriod>("today");
  if (!holdings.length) return <p>No IBKR positions opened outside Orbit.</p>;
  const groups = groupHoldingPnl(holdings, period);
  return <section className="holding-drivers" aria-label="Holdings P&amp;L drivers">
    <div className="holding-analysis-heading">
      <div>
        <h3>{period === "today" ? "Today’s net P&L" : "Net unrealized P&L"}</h3>
        <strong className="holding-driver-net live-mono">{holdingMoney(groups.net, true)}</strong>
      </div>
      <div className="live-seg" role="group" aria-label="P&amp;L period">
        {periods.map(([key, label]) => <Button key={key} aria-pressed={key === period} onClick={() => setPeriod(key)}>{label}</Button>)}
      </div>
    </div>
    <div className="holding-driver-groups">
      <DriverGroup label="Gains" rows={groups.gains} tone="up" />
      <DriverGroup label="Losses" rows={groups.losses} tone="down" />
      <DriverGroup label="No change" rows={groups.flat} />
      <DriverGroup label="Unavailable P&L" rows={groups.unavailable} />
    </div>
    <p className="holding-analysis-footer">Positions with P&amp;L: {holdings.length - groups.unavailable.length} of {holdings.length}</p>
  </section>;
}

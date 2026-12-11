import type { HoldingExposureRow, HoldingsExposureData } from "@/types/holdingsAnalytics";
import type { LiveHolding } from "./api";
import { HoldingSideBadge } from "./HoldingSideBadge";
import { holdingMoney, holdingSide, measureHoldingsExposure } from "./holdingsDisplay";

function ExposureTotals({ exposure }: { exposure: HoldingsExposureData }) {
  const metrics = [
    ["Gross market value", exposure.gross],
    ["Long market value", exposure.long],
    ["Short market value", exposure.short],
    ["Net market value", exposure.net],
  ] as const;
  return <dl className="holding-exposure-totals">
    {metrics.map(([label, value]) => <div key={label}>
      <dt>{label}</dt>
      <dd className="live-mono">{holdingMoney(value)}</dd>
    </div>)}
  </dl>;
}

function grossShareLabel(share: number | null) {
  if (share == null) return "Unavailable";
  if (share > 0 && share < 0.001) return "<0.1%";
  return `${(share * 100).toFixed(1)}%`;
}

function ConcentrationRow({ row }: { row: HoldingExposureRow }) {
  const { holding, marketValue, grossShare } = row;
  const side = holdingSide(holding.quantity);
  return <tr>
    <th scope="row">{holding.label}</th>
    <td><HoldingSideBadge side={side} /></td>
    <td aria-hidden="true">
      {grossShare != null && <span className="holding-exposure-track" data-side={side}>
        <span style={{ inlineSize: `${grossShare * 100}%` }} data-visible={grossShare > 0 || undefined} />
      </span>}
    </td>
    <td className="num live-mono">{holdingMoney(marketValue, true)}</td>
    <td className="num live-mono">{grossShareLabel(grossShare)}</td>
  </tr>;
}

export function HoldingsExposure({ holdings }: { holdings: readonly LiveHolding[] }) {
  if (!holdings.length) return <p>No IBKR positions opened outside Orbit.</p>;
  const exposure = measureHoldingsExposure(holdings);
  return <section className="holding-exposure" aria-label="Holdings exposure">
    <ExposureTotals exposure={exposure} />
    <div className="holding-analysis-heading">
      <h3>Concentration by position</h3>
      <p>Share of gross market value</p>
    </div>
    <div className="live-table-wrap">
      <table className="live-table holding-exposure-table" aria-label="Concentration by position">
        <thead><tr>
          <th scope="col">Ticker</th><th scope="col">Side</th><th scope="col" aria-hidden="true" />
          <th scope="col" className="num">Market value</th><th scope="col" className="num">Gross share</th>
        </tr></thead>
        <tbody>{exposure.rows.map((row) => <ConcentrationRow key={row.holding.conid} row={row} />)}</tbody>
      </table>
    </div>
    <footer className="holding-analysis-footer">
      <p>Gross adds the absolute market values of long and short positions.</p>
      <p>Positions with a market value: {exposure.valuedCount} of {holdings.length}</p>
    </footer>
  </section>;
}

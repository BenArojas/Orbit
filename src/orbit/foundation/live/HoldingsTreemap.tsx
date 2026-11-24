import { useState } from "react";
import { fmtMoney, fmtSignedMoney, type LiveHolding } from "./api";
import { boxColor, pctLabel } from "./holdingsDisplay";
import type { TreeBox } from "./treemapLayout";

function TreemapLegend({ holdings, totalValue }: { holdings: LiveHolding[]; totalValue: number }) {
  return <div className="live-treemap-legend">
    {holdings.map((h) => {
      const share = totalValue > 0 && h.market_value ? `${((Number(h.market_value) / totalValue) * 100).toFixed(0)}%` : "—";
      return <div key={h.conid} className="live-treemap-legend-item">
        <span className={`live-treemap-swatch ${h.is_option ? "opt" : ""}`} style={{ backgroundColor: boxColor(h.unrealized_pct) }} />
        <strong>{h.label}</strong>
        {h.is_option && <span className="live-opt-badge">Option</span>}
        <span className="live-mono">{fmtMoney(h.market_value)} ({share})</span>
      </div>;
    })}
  </div>;
}

export function HoldingsTreemap({ treeBoxes, holdings, totalValue }: {
  treeBoxes: TreeBox[];
  holdings: LiveHolding[];
  totalValue: number;
}) {
  const [hovered, setHovered] = useState<LiveHolding | null>(null);
  return <div className="live-treemap" aria-label="Holdings treemap">
    {treeBoxes.length === 0 ? <p>No valued holdings available for treemap.</p> : <>
      <svg viewBox="0 0 640 260" role="img" aria-label="Portfolio treemap by market value">
        <defs>
          <pattern id="orbit-opt-hatch" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <line x1="0" y1="0" x2="0" y2="7" stroke="var(--ink)" strokeOpacity="0.2" strokeWidth="2.5" />
          </pattern>
        </defs>
        {treeBoxes.map(({ item, x, y, w, h }) => {
          const rw = Math.max(0, w - 3);
          const rh = Math.max(0, h - 3);
          const showName = rh >= 28 && rw >= item.label.length * 7.2 + 16;
          const showSub = showName && rh >= 48 && rw >= 110;
          return <g key={item.conid} onMouseEnter={() => setHovered(item)} onMouseLeave={() => setHovered(null)}>
            <rect x={x + 1.5} y={y + 1.5} width={rw} height={rh} rx="6" fill={boxColor(item.unrealized_pct)} />
            {item.is_option && (
              <rect x={x + 1.5} y={y + 1.5} width={rw} height={rh} rx="6" fill="url(#orbit-opt-hatch)" />
            )}
            {showName && <text x={x + 10} y={y + 20} fill="var(--ink)" fontSize="11" fontWeight="700">{item.label}</text>}
            {showSub && <text x={x + 10} y={y + 36} fill="var(--ink2)" fontSize="10">{fmtMoney(item.market_value)} · {pctLabel(item.unrealized_pct)}</text>}
          </g>;
        })}
      </svg>
      <p>
        {hovered
          ? `${hovered.label} (${hovered.is_option ? "Option" : hovered.sec_type}): ${fmtMoney(hovered.market_value)} · ${pctLabel(hovered.unrealized_pct)} · ${fmtSignedMoney(hovered.unrealized_pnl)}`
          : "Size shows market value, color shows gain, diagonal stripes mark options."}
      </p>
      <TreemapLegend holdings={holdings} totalValue={totalValue} />
    </>}
  </div>;
}

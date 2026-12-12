import { useId } from "react";
import type { OptionThesis, RankedContract } from "@/types/optionComparison";
import { formatUsd } from "../optionDisplay";

const WIDTH = 560;
const HEIGHT = 204;
const PAD = { x: 58, top: 14, bottom: 32 };

function chartScale(points: RankedContract["payoff"]) {
  const low = Math.min(...points.map(({ spot }) => spot));
  const high = Math.max(...points.map(({ spot }) => spot));
  const minPnl = Math.min(0, ...points.map(({ pnl }) => pnl));
  const maxPnl = Math.max(0, ...points.map(({ pnl }) => pnl));
  return {
    x: (spot: number) => PAD.x + ((spot - low) / (high - low || 1)) * (WIDTH - PAD.x - 18),
    y: (pnl: number) => HEIGHT - PAD.bottom - ((pnl - minPnl) / (maxPnl - minPnl || 1)) * (HEIGHT - PAD.bottom - PAD.top),
    minPnl, maxPnl,
  };
}

export function OptionPayoffChart({ contract, thesis }: { contract: RankedContract; thesis: OptionThesis }) {
  const title = useId();
  const points = contract.payoff;
  if (points.length < 2) return null;
  const { x, y, minPnl, maxPnl } = chartScale(points);
  const levels = [{ price: Number(thesis.invalidation), label: "Invalidation" },
    { price: Number(thesis.trigger), label: "Trigger" }, { price: Number(thesis.target), label: "Target" }];
  return <figure className="option-compare-payoff">
    <figcaption id={title}>Estimated P&L at the expected move time</figcaption>
    <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-labelledby={title}>
      {[minPnl, 0, maxPnl].filter((value, index, all) => all.indexOf(value) === index).map((value) =>
        <g key={value}>
          <line x1={PAD.x} x2={WIDTH - 18} y1={y(value)} y2={y(value)} data-zero={value === 0 || undefined} />
          <text x={PAD.x - 8} y={y(value) + 4} textAnchor="end">{formatUsd(value, true)}</text>
        </g>)}
      {levels.map(({ price, label }) => <g key={label}>
        <line x1={x(price)} x2={x(price)} y1={PAD.top} y2={HEIGHT - PAD.bottom} data-level="true" />
        <text x={x(price)} y={HEIGHT - 10} textAnchor="middle">{formatUsd(price, true)}</text>
      </g>)}
      <polyline points={points.map(({ spot, pnl }) => `${x(spot)},${y(pnl)}`).join(" ")} />
      {[{ price: Number(thesis.target), pnl: contract.target_pnl, tone: "gain" },
        { price: Number(thesis.invalidation), pnl: contract.invalidation_pnl, tone: "loss" }].map(({ price, pnl, tone }) =>
        <circle key={tone} cx={x(price)} cy={y(pnl)} r="4" data-tone={tone} />)}
    </svg>
    <p>Underlying price on the horizontal axis. One contract or spread, before commissions.</p>
  </figure>;
}

import { Button } from "@ui-sdk/react/button";
import { useMiniOptionChain } from "./useOptionsCopilot";
import { planError } from "./api";
import type { MiniChainLeg } from "@/types/optionsCopilot";

function LegCell({ leg, onPick }: { leg: MiniChainLeg | null; onPick: (leg: MiniChainLeg) => void }) {
  if (!leg) return <td>—</td>;
  const warn = leg.liquidity_status === "wide_spread" || leg.liquidity_status === "thin";
  return <td>
    <Button type="button" onClick={() => onPick(leg)}>
      {leg.bid != null && leg.ask != null ? `${leg.bid.toFixed(2)} / ${leg.ask.toFixed(2)}` : "Quote n/a"}
    </Button>
    {warn && <span className="mini-chain-warn" title={leg.liquidity_warning ?? undefined}> {leg.liquidity_status}</span>}
  </td>;
}

export function MiniOptionChain({
  underlyingConid,
  expiration,
  onSelectLeg,
}: {
  underlyingConid: number | undefined;
  expiration: string;
  onSelectLeg: (leg: MiniChainLeg, strike: number) => void;
}) {
  const query = useMiniOptionChain(underlyingConid, expiration, 5);
  if (!underlyingConid || !expiration) return null;
  if (query.isFetching) return <p role="status">Loading ATM mini-chain…</p>;
  if (query.error) return <p role="alert">{planError(query.error)}</p>;
  const data = query.data;
  if (!data || !data.strikes.length) return null;

  return <section className="mini-option-chain" aria-label="ATM mini option chain">
    <p>
      <strong>{data.underlying_symbol} · {data.expiration} ({data.dte} DTE)</strong>
      {data.spot_price != null && ` · Spot $${data.spot_price.toFixed(2)}`}
      {data.expected_move != null && ` · Expected move ±$${data.expected_move.toFixed(2)}`}
    </p>
    <table>
      <thead><tr><th>Calls (Bid / Ask)</th><th>Strike</th><th>Puts (Bid / Ask)</th></tr></thead>
      <tbody>
        {data.strikes.map((row) => (
          <tr key={row.strike} data-atm={row.is_atm ? "true" : undefined}>
            <LegCell leg={row.call} onPick={(leg) => onSelectLeg(leg, row.strike)} />
            <td><strong>${row.strike}{row.is_atm ? " ATM" : ""}</strong></td>
            <LegCell leg={row.put} onPick={(leg) => onSelectLeg(leg, row.strike)} />
          </tr>
        ))}
      </tbody>
    </table>
  </section>;
}

import { Button } from "@ui-sdk/react/button";
import { useMiniOptionChain } from "./useOptionsCopilot";
import { planError } from "./api";
import { formatOptionDate, formatUsd, optionMidPrice } from "./optionDisplay";
import type { MiniChainLeg } from "@/types/optionsCopilot";

function legQuoteText(leg: MiniChainLeg): { main: string; title?: string } | null {
  if (leg.bid != null && leg.ask != null && leg.ask > 0) {
    const mid = optionMidPrice(leg.bid, leg.ask);
    return {
      main: `${leg.bid.toFixed(2)} / ${leg.ask.toFixed(2)}`,
      title: mid != null ? `Mid $${mid.toFixed(2)} · Click to select & fill limit` : "Click to select",
    };
  }
  if (leg.last != null && leg.last > 0) return { main: `Last ${leg.last.toFixed(2)}` };
  return null;
}

function LegCell({ leg, strike, selected, anyQuoted, onPick }: {
  leg: MiniChainLeg | null; strike: number; selected: boolean; anyQuoted: boolean; onPick: (leg: MiniChainLeg) => void;
}) {
  if (!leg) return <td className="mini-chain-empty">—</td>;
  const quote = legQuoteText(leg);
  const sideLabel = leg.right === "C" ? "Call" : "Put";
  const warn = quote && (leg.liquidity_status === "wide_spread" || leg.liquidity_status === "thin");
  return <td>
    <button type="button" className="mini-chain-pick" data-selected={selected || undefined}
      data-unquoted={!quote || undefined} aria-pressed={selected} title={quote?.title}
      aria-label={`Select $${strike} ${sideLabel}`} onClick={() => onPick(leg)}>
      {quote ? <span className="mini-chain-price">{quote.main}</span>
        : <span className="mini-chain-select-label">{anyQuoted ? "Unquoted" : `Select ${sideLabel}`}</span>}
      {warn && <span className="mini-chain-warn" title={leg.liquidity_warning ?? undefined}>
        {leg.liquidity_status === "wide_spread" ? "Wide" : "Thin"}
      </span>}
    </button>
  </td>;
}

export function MiniOptionChain({
  underlyingConid, expiration, selectedConid, onSelectLeg, onHide,
}: {
  underlyingConid: number | undefined; expiration: string; selectedConid?: number;
  onSelectLeg: (leg: MiniChainLeg, strike: number) => void;
  onHide?: () => void;
}) {
  const query = useMiniOptionChain(underlyingConid, expiration, 5);
  if (!underlyingConid || !expiration) return null;
  if (query.isFetching) return <div className="mini-option-chain mini-chain-status" role="status">Loading ATM mini-chain…</div>;
  if (query.error) return <div className="mini-option-chain mini-chain-status" role="alert">{planError(query.error)}</div>;
  const data = query.data;
  const listedRows = (data?.strikes ?? []).filter((row) => row.call || row.put);
  if (!data || !listedRows.length) return <div className="mini-option-chain mini-chain-status" role="status">No listed strikes around ATM for this expiry.</div>;
  const anyQuoted = listedRows.some((row) => (row.call && legQuoteText(row.call)) || (row.put && legQuoteText(row.put)));
  const metaParts = [
    `${data.dte} DTE`,
    data.spot_price != null ? `Spot ${formatUsd(data.spot_price)}` : null,
    data.expected_move != null ? `Exp. move ±${formatUsd(data.expected_move)}` : null,
  ].filter(Boolean).join(" · ");

  return <section className="mini-option-chain" aria-label="ATM mini option chain">
    <header className="mini-chain-meta">
      <div>
        <strong>{data.underlying_symbol} · {formatOptionDate(data.expiration)}</strong>
        <span className="mini-chain-submeta">{metaParts}</span>
      </div>
      {onHide && <Button type="button" className="option-secondary-btn" onClick={onHide}>Hide ATM mini-chain</Button>}
    </header>
    {!anyQuoted && <p className="mini-chain-notice" role="status">
      Live option quotes are unavailable right now. Pick any strike below and enter your limit premium manually.
    </p>}
    <div className="mini-chain-table-wrap">
      <table>
        <thead><tr>
          <th scope="col">{anyQuoted ? "Calls (Bid / Ask)" : "Calls"}</th>
          <th scope="col" className="mini-chain-strike-col">Strike</th>
          <th scope="col">{anyQuoted ? "Puts (Bid / Ask)" : "Puts"}</th>
        </tr></thead>
        <tbody>{listedRows.map((row) => (
          <tr key={row.strike} data-atm={row.is_atm ? "true" : undefined}>
            <LegCell leg={row.call} strike={row.strike} selected={!!selectedConid && row.call?.conid === selectedConid}
              anyQuoted={anyQuoted} onPick={(leg) => onSelectLeg(leg, row.strike)} />
            <th scope="row" className="mini-chain-strike-col">
              <span className="mini-chain-strike-grid">
                <span aria-hidden="true" />
                <strong>${row.strike}</strong>
                {row.is_atm ? <span className="mini-chain-atm-badge">ATM</span> : <span aria-hidden="true" />}
              </span>
            </th>
            <LegCell leg={row.put} strike={row.strike} selected={!!selectedConid && row.put?.conid === selectedConid}
              anyQuoted={anyQuoted} onPick={(leg) => onSelectLeg(leg, row.strike)} />
          </tr>
        ))}</tbody>
      </table>
    </div>
  </section>;
}

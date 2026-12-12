import { useEffect, useState } from "react";
import { Button } from "@ui-sdk/react/button";
import type { OptionComparisonResult, OptionSelection, OptionThesis, RankedContract } from "@/types/optionComparison";
import { formatOptionDate, formatUsd } from "../optionDisplay";
import { OptionPayoffChart } from "./OptionPayoffChart";

function selectionKey(selection: OptionSelection) {
  return `${selection.expiry}:${selection.long_conid}:${selection.short_conid ?? ""}`;
}

export function describeOptionContract(row: RankedContract) {
  const { long, short } = row.candidate;
  const side = long.right === "C" ? "call" : "put";
  const strike = (value: number) => formatUsd(value, Number.isInteger(value));
  return short ? `${strike(long.strike)} / ${strike(short.strike)} ${side} spread` : `${strike(long.strike)} ${side}`;
}

function comparisonTime(value: string) {
  return new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function useExpired(until: string | null) {
  const [clock, setClock] = useState(() => Date.now());
  useEffect(() => {
    if (!until) return;
    const finish = Date.parse(until);
    const timer = setTimeout(() => setClock(Date.now()), Math.max(0, finish - Date.now()));
    return () => clearTimeout(timer);
  }, [until]);
  return !!until && Math.max(Date.now(), clock) >= Date.parse(until);
}

function Outcome({ pnl, scale }: { pnl: number; scale: number }) {
  return <span className="option-compare-outcome" data-tone={pnl < 0 ? "loss" : "gain"}>
    <strong>{pnl > 0 && "+"}{formatUsd(pnl)}</strong>
    <i aria-hidden="true"><i style={{ width: `${Math.min(100, Math.abs(pnl) / scale * 100)}%` }} /></i>
  </span>;
}

function ContractRow({ row, scale, disabled, rankVisible, onReview }: {
  row: RankedContract; scale: number; disabled: boolean; rankVisible: boolean; onReview: (selection: OptionSelection) => void;
}) {
  return <tr data-leading={rankVisible && row.rank === 1 || undefined}>
    <th scope="row"><strong>{describeOptionContract(row)}</strong><small>{formatOptionDate(row.candidate.long.expiry)}</small></th>
    <td data-label="Max debit"><strong>{formatUsd(row.cost)}</strong></td>
    <td data-label="At target"><Outcome pnl={row.target_pnl} scale={scale} /></td>
    <td data-label="At invalidation"><Outcome pnl={row.invalidation_pnl} scale={scale} /></td>
    <td data-label="Reward / risk">{rankVisible ? <><strong className="option-compare-ratio">{row.reward_risk.toFixed(2)}×</strong>
      <small>{row.stressed_ratio == null ? "Stress ratio unavailable" : `${row.stressed_ratio.toFixed(2)}× stressed`}</small>
      {row.stressed_rank != null && row.stressed_rank !== row.rank && <small>Stress rank #{row.stressed_rank}</small>}
    </> : <small>Recheck to rank</small>}</td>
    <td><Button type="button" disabled={disabled} onClick={() => onReview(row.candidate.selection)}
      aria-label={`Review plan for ${describeOptionContract(row)} expiring ${formatOptionDate(row.candidate.long.expiry)}`}>Review plan</Button></td>
  </tr>;
}

function PricingDetails({ result }: { result: OptionComparisonResult }) {
  return <details className="option-compare-pricing">
    <summary>Pricing inputs and coverage</summary>
    <p>Checked {comparisonTime(result.checked_at)}. {result.coverage.requested_strikes} strike lookups · {result.coverage.usable_legs} usable legs ·
      {" "}{result.coverage.considered_structures} structures · {result.coverage.unranked_structures} unranked.</p>
    {!!result.coverage.checked_expiries.length && <p>
      Checked expiries {result.coverage.checked_expiries.map(formatOptionDate).join(", ")}
      {result.coverage.eligible_expiries.length > result.coverage.checked_expiries.length
        && ` · ${result.coverage.eligible_expiries.length} fit the requested window`}
    </p>}
    {!!result.coverage.checked_contracts.length && <ul aria-label="Checked contract identities">
      {result.coverage.checked_contracts.map((item) => <li key={selectionKey(item)}>
        {formatOptionDate(item.expiry)} · {formatUsd(item.long_strike)} · IBKR {item.long_conid}
      </li>)}
    </ul>}
    <ul>{result.assumptions.map((item) => <li key={item}>{item}</li>)}</ul>
  </details>;
}

function PayoffDetails({ contracts, thesis }: { contracts: RankedContract[]; thesis: OptionThesis }) {
  const [id, setId] = useState(() => selectionKey(contracts[0].candidate.selection));
  const active = contracts.find((row) => selectionKey(row.candidate.selection) === id) ?? contracts[0];
  return <details className="option-compare-pricing">
    <summary>Payoff chart</summary>
    <label>Chart contract
      <select value={selectionKey(active.candidate.selection)} onChange={(event) => setId(event.target.value)}>
        {contracts.map((row) => <option key={selectionKey(row.candidate.selection)} value={selectionKey(row.candidate.selection)}>
          {describeOptionContract(row)} · {formatOptionDate(row.candidate.long.expiry)}
        </option>)}
      </select>
    </label>
    <OptionPayoffChart contract={active} thesis={thesis} />
  </details>;
}

export function ContractComparison({ result, thesis, busy, changed, onReview }: {
  result: OptionComparisonResult; thesis: OptionThesis; busy: boolean; changed: boolean;
  onReview: (selection: OptionSelection) => void;
}) {
  const expired = useExpired(result.valid_until);
  const [showAll, setShowAll] = useState(false);
  const contracts = result.contracts;
  const scale = Math.max(1, ...contracts.flatMap((row) => [Math.abs(row.target_pnl), Math.abs(row.invalidation_pnl)]));
  return <section className="option-compare-results" aria-label="Contract comparison" data-expired={expired || undefined}>
    <header><h3>Estimated outcomes</h3><span>{comparisonTime(thesis.expected_move_at)} · Per contract or spread</span></header>
    {changed && <p role="status">Inputs changed. Compare again before reviewing a plan.</p>}
    {!changed && expired && contracts.length > 0 && <p role="status">Quotes have aged. Review a contract to recheck its price.</p>}
    {contracts.length === 0 ? <div className="option-compare-empty" role="status">
      <strong>No reliable comparison</strong><p>{result.reason}</p>
    </div> : <>
      <table className="option-compare-table">
        <thead><tr><th>Contract</th><th>Max debit</th><th>At {formatUsd(thesis.target)}</th>
          <th>At {formatUsd(thesis.invalidation)}</th><th>Reward / risk</th><th>Plan</th></tr></thead>
        <tbody>{(showAll ? contracts : contracts.slice(0, 3)).map((row) => <ContractRow key={selectionKey(row.candidate.selection)}
          row={row} scale={scale} disabled={busy || changed} rankVisible={!changed && !expired} onReview={onReview} />)}</tbody>
      </table>
      {contracts.length > 3 && <Button className="option-compare-show" type="button" aria-expanded={showAll} onClick={() => setShowAll(!showAll)}>
        {showAll ? "Show top 3" : `Show all ${contracts.length}`}
      </Button>}
      <p className="option-compare-stress">Stress test · 7 days later and implied volatility 4 points lower.</p>
      <p className="option-compare-risk">Invalidation is informational. The full debit is at risk.</p>
      <PayoffDetails contracts={contracts} thesis={thesis} />
    </>}
    <PricingDetails result={result} />
  </section>;
}

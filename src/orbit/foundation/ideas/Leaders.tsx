import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { parallaxApi, type RSLeader } from "@/modules/parallax/api";
import { errorText, valueText, type Candidate, type CandidatePool } from "./api";

type OpenCandidate = (name: Candidate, compare?: boolean) => void;

function publishedAt(date: string | null) {
  const timestamp = Date.parse(date ?? "");
  return Number.isFinite(timestamp) ? new Date(timestamp).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" }) : "date unavailable";
}

function LeaderRow({ ranked, candidate, list, open, add, busy }: {
  ranked: RSLeader; candidate?: Candidate; list: string; open: OpenCandidate;
  add: (conid: number) => void; busy: boolean;
}) {
  const { symbol } = ranked;
  const listed = !!candidate?.lists.includes(list);
  return <tr>
    <td>{candidate ? <button className="setup-ticker" type="button" aria-label={`Open ${symbol} chart`} onClick={() => open(candidate)}>{symbol} <span aria-hidden="true">↗</span></button> : <strong>{symbol}</strong>}</td>
    <td>{ranked.company_name || candidate?.name || "—"}</td>
    <td className="leader-rs">{ranked.published_percentile == null ? "—" : valueText(ranked.published_percentile)}</td>
    <td><div className="leader-actions">
      {candidate && <button type="button" aria-label={`Compare ${symbol}`} onClick={() => open(candidate, true)}>Compare</button>}
      {candidate && list && (listed ? <span>In list</span> : <button type="button" aria-label={`Add ${symbol} to watchlist`} disabled={busy} onClick={() => add(candidate.conid)}>Add to list</button>)}
      {!candidate && <span>Awaiting verification</span>}
    </div></td>
  </tr>;
}

export function Leaders({ pool, open, onOpenWatchlists, brokerConnected }: {
  pool: CandidatePool; open: OpenCandidate; onOpenWatchlists: () => void; brokerConnected: boolean;
}) {
  const [list, setList] = useState("");
  const selected = pool.watchlists.find(({ id }) => id === list)?.id ?? pool.watchlists[0]?.id ?? "";
  const client = useQueryClient();
  const update = useMutation({
    mutationFn: async (conid: number | null) => {
      if (conid === null) { await parallaxApi.refreshRSLeaders(); return; }
      await parallaxApi.watchlistAddInstrument(selected, conid);
    },
    onSuccess: () => client.invalidateQueries({ queryKey: ["ideas", "candidates"] }),
  });
  const { rs } = pool;
  const rows = [...rs.items].sort((a, b) => a.source_rank - b.source_rank);
  const candidates = new Map(pool.items.map((item) => [item.conid, item]));
  const stale = rs.status === "stale" || rs.freshness === "stale";
  return <section className="foundation-card setup-scan leaders-panel" aria-labelledby="ideas-leaders">
    <div className="setup-scan-header">
      <div><h2 id="ideas-leaders">Leaders</h2><p>Fred6725 · Published {publishedAt(rs.source_published_at)}{stale && <span className="leaders-stale"> · Stale</span>}</p></div>
      {selected ? <label className="leaders-list-picker">Save to watchlist<select value={selected} onChange={(event) => setList(event.target.value)} disabled={update.isPending}>
        {pool.watchlists.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}
      </select></label> : <Button onClick={onOpenWatchlists}>Open watchlists</Button>}
    </div>
    {rows.length > 0 ? <table className="leaders-table" aria-label="Published relative strength leaders">
      <thead><tr><th scope="col">Ticker</th><th scope="col">Company</th><th scope="col">Published RS</th><th scope="col">Actions</th></tr></thead>
      <tbody>{rows.map((ranked) => <LeaderRow key={ranked.symbol} ranked={ranked} candidate={ranked.conid ? candidates.get(ranked.conid) : undefined}
        list={selected} open={open} add={(conid) => update.mutate(conid)} busy={update.isPending} />)}</tbody>
    </table> : <div className="setup-scan-message" role="status"><p>{rs.status === "verifying" ? "Verifying the published list." : "No published leaders are saved yet."}</p></div>}
    {update.error && <div className="setup-scan-message" role="alert"><p>{errorText(update.error)}</p></div>}
    <details className="setup-scan-message">
      <summary>Source details</summary>
      <p>Published top {rs.coverage_limit ?? 30}. Relative strength is unknown for symbols outside this list.</p>
      {rs.source_revision && <p>Source revision · {rs.source_revision}</p>}
      {rs.issues.map((issue) => <p key={issue}>{issue}</p>)}
      {brokerConnected ? <Button onClick={() => update.mutate(null)} disabled={update.isPending}>{update.isPending && update.variables === null ? "Checking…" : "Check for new list"}</Button>
        : <p>Connect the paper broker to check for a new list.</p>}
    </details>
  </section>;
}

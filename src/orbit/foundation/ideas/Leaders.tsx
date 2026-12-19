import { useFoundationPreferences } from "../preferences";
import { Button } from "@ui-sdk/react/button";
import type { RSLeader } from "@/modules/parallax/api";
import { errorText, valueText, type Candidate, type CandidatePool } from "./api";
import { usePublishedLeadersRefresh } from "./usePublishedLeadersRefresh";

type OpenCandidate = (name: Candidate, compare?: boolean) => void;

function publishedAt(date: string | null) {
  const timestamp = Date.parse(date ?? "");
  return Number.isFinite(timestamp) ? new Date(timestamp).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" }) : "date unavailable";
}

function lastChecked(date?: string | null) {
  const timestamp = Date.parse(date ?? "");
  return Number.isFinite(timestamp) ? new Date(timestamp).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "Not checked yet";
}

function LeaderRow({ ranked, candidate, open }: { ranked: RSLeader; candidate?: Candidate; open: OpenCandidate }) {
  const { symbol } = ranked;
  return <tr>
    <td>{candidate ? <button className="leader-ticker" type="button" aria-label={`Open ${symbol} chart`} onClick={() => open(candidate)}>{symbol}</button>
      : <strong title="Awaiting verification">{symbol}</strong>}</td>
    <td>{ranked.company_name || candidate?.name || "—"}</td>
    <td className="leader-rs">{ranked.published_percentile == null ? "—" : <span>{valueText(ranked.published_percentile)}</span>}</td>
  </tr>;
}

export function Leaders({ pool, open, onOpenWatchlists, brokerConnected }: {
  pool: CandidatePool; open: OpenCandidate; onOpenWatchlists: () => void; brokerConnected: boolean;
}) {
  const proDetails = useFoundationPreferences((state) => state.proDetails);
  const update = usePublishedLeadersRefresh();
  const { rs } = pool;
  const rows = [...rs.items].sort((a, b) => a.source_rank - b.source_rank);
  const candidates = new Map(pool.items.map((item) => [item.conid, item]));
  const stale = rs.status === "stale" || rs.freshness === "stale";
  return <section className="foundation-card setup-scan leaders-panel" aria-labelledby="ideas-leaders">
    <div className="setup-scan-header leaders-heading">
      <div><h2 id="ideas-leaders">Leaders</h2><p>Fred6725 · Published {publishedAt(rs.source_published_at)}{stale && <span className="leaders-stale">Stale snapshot</span>}</p>
        <p>Last checked · {lastChecked(rs.checked_at)}</p></div>
      <div className="ideas-row">
        <Button onClick={onOpenWatchlists}>Open watchlists</Button>
        <Button onClick={() => update.mutate()} disabled={!brokerConnected || update.isPending}>{update.isPending ? "Checking…" : "Check for new list"}</Button>
      </div>
    </div>
    {stale && <p className="setup-scan-message">This list is for reference only. A stock can still enter the scan through IBKR or a watchlist.</p>}
    {rows.length > 0 ? <table className="leaders-table" aria-label="Published relative strength leaders">
      <thead><tr><th scope="col">Ticker</th><th scope="col">Company</th><th scope="col">Published RS</th></tr></thead>
      <tbody>{rows.map((ranked) => <LeaderRow key={ranked.symbol} ranked={ranked}
        candidate={ranked.conid ? candidates.get(ranked.conid) : undefined} open={open} />)}</tbody>
    </table> : <div className="setup-scan-message" role="status"><p>{rs.status === "verifying" ? "Verifying the published list." : "No published leaders are saved yet."}</p></div>}
    {update.error && <div className="setup-scan-message" role="alert"><p>{errorText(update.error)}</p></div>}
    {!update.isPending && update.data && <p className="setup-scan-message" role="status">
      {update.data.result.issues.some((issue) => issue.startsWith("Fred source check failed")) ? "Couldn’t check Fred. Showing the last validated list."
        : update.data.result.status === "verifying" ? "Checking listings for the published update."
          : update.data.updated ? "Published leaders updated." : "No newer published list."}
    </p>}
    <details className="setup-scan-message">
      <summary>Source details</summary>
      <p>Published top {rs.coverage_limit ?? 30}. Relative strength is unknown for symbols outside this list.</p>
      {proDetails && rs.source_revision && <p>Source revision · {rs.source_revision}</p>}
      {rs.issues.map((issue) => <p key={issue}>{issue}</p>)}
      {!brokerConnected && <p>Connect the paper broker to check for a new list.</p>}
    </details>
  </section>;
}

import { useFoundationPreferences } from "../preferences";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { parallaxApi, type RSLeader } from "@/modules/parallax/api";
import { errorText, valueText, type Candidate, type CandidatePool } from "./api";

type OpenCandidate = (name: Candidate, compare?: boolean) => void;

function publishedAt(date: string | null) {
  const timestamp = Date.parse(date ?? "");
  return Number.isFinite(timestamp) ? new Date(timestamp).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" }) : "date unavailable";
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
  const client = useQueryClient();
  const update = useMutation({
    mutationFn: () => parallaxApi.refreshRSLeaders(),
    onSuccess: () => client.invalidateQueries({ queryKey: ["ideas", "candidates"] }),
  });
  const { rs } = pool;
  const rows = [...rs.items].sort((a, b) => a.source_rank - b.source_rank);
  const candidates = new Map(pool.items.map((item) => [item.conid, item]));
  const stale = rs.status === "stale" || rs.freshness === "stale";
  return <section className="foundation-card setup-scan leaders-panel" aria-labelledby="ideas-leaders">
    <div className="setup-scan-header leaders-heading">
      <div><h2 id="ideas-leaders">Leaders</h2><p>Fred6725 · Published {publishedAt(rs.source_published_at)}{stale && <span className="leaders-stale">Stale snapshot</span>}</p></div>
      <Button onClick={onOpenWatchlists}>Open watchlists</Button>
    </div>
    {rows.length > 0 ? <table className="leaders-table" aria-label="Published relative strength leaders">
      <thead><tr><th scope="col">Ticker</th><th scope="col">Company</th><th scope="col">Published RS</th></tr></thead>
      <tbody>{rows.map((ranked) => <LeaderRow key={ranked.symbol} ranked={ranked}
        candidate={ranked.conid ? candidates.get(ranked.conid) : undefined} open={open} />)}</tbody>
    </table> : <div className="setup-scan-message" role="status"><p>{rs.status === "verifying" ? "Verifying the published list." : "No published leaders are saved yet."}</p></div>}
    {update.error && <div className="setup-scan-message" role="alert"><p>{errorText(update.error)}</p></div>}
    <details className="setup-scan-message">
      <summary>Source details</summary>
      <p>Published top {rs.coverage_limit ?? 30}. Relative strength is unknown for symbols outside this list.</p>
      {proDetails && rs.source_revision && <p>Source revision · {rs.source_revision}</p>}
      {rs.issues.map((issue) => <p key={issue}>{issue}</p>)}
      {brokerConnected ? <Button onClick={() => update.mutate()} disabled={update.isPending}>{update.isPending ? "Checking…" : "Check for new list"}</Button>
        : <p>Connect the paper broker to check for a new list.</p>}
    </details>
  </section>;
}

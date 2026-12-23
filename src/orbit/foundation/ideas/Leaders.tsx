import { useRef, type ChangeEvent } from "react";
import { useFoundationPreferences } from "../preferences";
import { Button } from "@ui-sdk/react/button";
import type { RSLeader } from "@/modules/parallax/api";
import { marketTimestamp } from "@/utils/marketTimestamp";
import { errorText, valueText, type Candidate, type CandidatePool } from "./api";
import {
  useComputeLocalRSLeaders,
  useImportRSLeaders,
  usePublishedLeadersRefresh,
} from "./usePublishedLeadersRefresh";

type OpenCandidate = (name: Candidate, compare?: boolean) => void;

function sourceTime(date: string | null | undefined, fallback: string) {
  const timestamp = Date.parse(date ?? "");
  return Number.isFinite(timestamp) ? marketTimestamp(timestamp) : fallback;
}

function LeaderCheck({ rs, update }: {
  rs: CandidatePool["rs"]; update: ReturnType<typeof usePublishedLeadersRefresh>;
}) {
  if (update.isPending) return null;
  if (update.error) return <p className="setup-scan-message" role="alert">{errorText(update.error)}</p>;
  const failed = rs.issues.some((issue) => issue.startsWith("Fred source check failed"));
  if (failed) return <p className="setup-scan-message" role="status">
    The latest source check failed. {rs.items.length ? "Showing the last validated list." : "No saved list is available."}
  </p>;
  if (rs.status === "verifying" || !update.data || update.data.result.checked_at !== rs.checked_at) return null;
  return <p className="setup-scan-message" role="status">
    {update.data.updated ? "Published leaders updated." : "No newer published list."}
  </p>;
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
  const computeLocal = useComputeLocalRSLeaders();
  const importCsv = useImportRSLeaders();
  const fileRef = useRef<HTMLInputElement>(null);
  const { rs } = pool;
  const rows = [...rs.items].sort((a, b) => a.source_rank - b.source_rank);
  const candidates = new Map(pool.items.map((item) => [item.conid, item]));
  const stale = rs.status === "stale" || rs.freshness === "stale";
  const sourceName = rs.source_name || "Fred6725";
  const handleCsvPick = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    importCsv.mutate({ csvText: await file.text(), sourceLabel: file.name.slice(0, 60) });
  };
  return <section className="foundation-card setup-scan leaders-panel" aria-labelledby="ideas-leaders">
    <div className="setup-scan-header leaders-heading">
      <div><h2 id="ideas-leaders">Leaders</h2><p>{sourceName} · Published {sourceTime(rs.source_published_at, "date unavailable")}{stale && <span className="leaders-stale">Stale snapshot</span>}</p>
        <p>Last checked · {sourceTime(rs.checked_at, "Not checked yet")}</p></div>
      <div className="ideas-row">
        <Button onClick={onOpenWatchlists}>Open watchlists</Button>
        <Button onClick={() => computeLocal.mutate()} disabled={computeLocal.isPending}>
          {computeLocal.isPending ? "Computing…" : "Compute local RS"}
        </Button>
        <Button onClick={() => fileRef.current?.click()} disabled={!brokerConnected || importCsv.isPending}>
          {importCsv.isPending ? "Importing…" : "Import CSV"}
        </Button>
        <input ref={fileRef} type="file" accept=".csv,text/csv" hidden onChange={handleCsvPick} />
        <Button onClick={() => update.mutate()} disabled={!brokerConnected || update.isPending}>{update.isPending ? "Checking…" : "Check for new list"}</Button>
      </div>
    </div>
    <LeaderCheck rs={rs} update={update} />
    {computeLocal.error && <p className="setup-scan-message" role="alert">{errorText(computeLocal.error)}</p>}
    {importCsv.error && <p className="setup-scan-message" role="alert">{errorText(importCsv.error)}</p>}
    {rs.status === "verifying" && rows.length > 0 && <p className="setup-scan-message" role="status">Checking listings for a newer publication.</p>}
    {stale && <p className="setup-scan-message">
      {rs.freshness === "stale" && "This publication is over four days old. "}
      This list is for reference only. A stock can still enter the scan through IBKR or a watchlist.</p>}
    {rows.length > 0 ? <table className="leaders-table" aria-label="Published relative strength leaders">
      <thead><tr><th scope="col">Ticker</th><th scope="col">Company</th><th scope="col">Published RS</th></tr></thead>
      <tbody>{rows.map((ranked) => <LeaderRow key={ranked.symbol} ranked={ranked}
        candidate={ranked.conid ? candidates.get(ranked.conid) : undefined} open={open} />)}</tbody>
    </table> : <div className="setup-scan-message" role="status"><p>{rs.status === "verifying" ? "Verifying the published list." : "No published leaders are saved yet."}</p></div>}
    <details className="setup-scan-message">
      <summary>Source details</summary>
      <p>Published top {rs.coverage_limit ?? 30}. Relative strength is unknown for symbols outside this list.</p>
      {proDetails && rs.source_revision && <p>Source revision · {rs.source_revision}</p>}
      {rs.issues.map((issue) => <p key={issue}>{issue}</p>)}
      {!brokerConnected && <p>Connect the paper broker to check for a new list.</p>}
    </details>
  </section>;
}

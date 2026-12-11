import { useEffect, useId, useState } from "react";
import { Button } from "@ui-sdk/react/button";
import { ArrowRight, ChevronRight } from "lucide-react";
import type { SetupResultFilter, SetupScanRow } from "@/types/ideaSetup";
import type { IdeasMarket } from "./useIdeasMarket";
import { errorText, playbookNames, type Candidate, type CandidatePool } from "./api";
import { useSetupScan } from "./useSetupScan";
import { buildSetupScanRows, filterSetupRows, setupOutcomeLabel, setupRowOutcome } from "./setupInspectorModel";
import { outcomeTone, ScanPlaybooksPane, SetupDetailsPane } from "./SetupDetailsPane";

const batchSize = 10;
type OpenCandidate = (name: Candidate, compare?: boolean) => void;
type AskAboutSetup = (candidate: Candidate, evidence?: string) => void;

function pausedMessage(scan: ReturnType<typeof useSetupScan>, connection: IdeasMarket["connection"], size: number) {
  if (connection === "checking") return "Waiting for broker status.";
  if (!scan.connected) return "Scan paused until the paper broker connects.";
  if (!size) return "Add a local watchlist or open Leaders to find tickers to scan.";
  if (!scan.posture) return "Waiting for completed-session market evidence.";
  if (scan.settings.isPending) return "Loading playbook settings…";
  if (!scan.active.length) return "No playbooks are active for this market stance.";
  return "Checking setups…";
}

function emptyFilterHeading(filter: SetupResultFilter, checked: number) {
  if (!checked && filter === "matches") return "Not enough price data yet";
  if (filter === "matches") return "No matches so far";
  if (filter === "near") return "No tickers 1 rule away";
  return "No scanned tickers yet";
}

function rowPillText(row: SetupScanRow) {
  if (row.match) return playbookNames[row.match.id];
  return setupOutcomeLabel(setupRowOutcome(row));
}

function SetupSummaryStrip({ total, checked, needsData, unscanned }: {
  total: number; checked: number; needsData: number; unscanned: number;
}) {
  return <dl className="setup-summary-strip" aria-label="Scan coverage">
    <div><dt>Candidates</dt><dd>{total}</dd></div>
    <div><dt>Checked</dt><dd>{checked}</dd></div>
    <div><dt>Need more data</dt><dd data-tone={needsData > 0 ? "warn" : undefined}>{needsData}</dd></div>
    <div><dt>Not scanned</dt><dd>{unscanned}</dd></div>
  </dl>;
}

function SetupFilterBar({ filter, onFilter, matches, near, scanned }: {
  filter: SetupResultFilter; onFilter: (next: SetupResultFilter) => void; matches: number; near: number; scanned: number;
}) {
  const filters: { id: SetupResultFilter; label: string; count: number }[] = [
    { id: "matches", label: "Matches", count: matches },
    { id: "near", label: "1 rule away", count: near },
    { id: "scanned", label: "All scanned", count: scanned },
  ];
  return <div className="setup-filter-bar">
    <div className="setup-filter-group" role="group" aria-label="Filter scanned tickers">
      {filters.map((item) => <button key={item.id} type="button" aria-pressed={filter === item.id}
        onClick={() => onFilter(item.id)}>
        <span>{item.label}</span> <strong>{item.count}</strong>
      </button>)}
    </div>
    <span className="setup-sources-note">Sources · Published leaders + watchlists</span>
  </div>;
}

function SetupTickerList({ rows, selectedConid, onSelect }: {
  rows: readonly SetupScanRow[]; selectedConid: number | null; onSelect: (conid: number) => void;
}) {
  return <div className="setup-list" aria-label="Scanned tickers">
    <div className="setup-list-head" aria-hidden="true"><span>Ticker</span><span>Result</span></div>
    <div className="setup-list-body">{rows.map((row) => {
      const outcome = setupRowOutcome(row);
      const active = row.candidate.conid === selectedConid;
      return <button key={row.candidate.conid} type="button" className="setup-list-row"
        aria-pressed={active} onClick={() => onSelect(row.candidate.conid)}>
        <strong>{row.candidate.symbol}</strong>
        <span className="setup-pill" data-tone={outcomeTone(outcome)}>{rowPillText(row)}</span>
        <ChevronRight size={14} className="setup-list-chevron" aria-hidden="true" />
      </button>;
    })}</div>
  </div>;
}

function SetupEmptySplit({ filter, checked, hasScanned, onReviewScanned, active, posture }: {
  filter: SetupResultFilter; checked: number; hasScanned: boolean;
  onReviewScanned: () => void; active: ReturnType<typeof useSetupScan>["active"]; posture: ReturnType<typeof useSetupScan>["posture"];
}) {
  return <div className="setup-workspace setup-workspace-empty">
    <div className="setup-empty-pane" role="status">
      <h3>{emptyFilterHeading(filter, checked)}</h3>
      <p>{checked ? "Review a ticker to see how it was evaluated." : "There isn’t enough price data to evaluate these tickers."}</p>
      {filter !== "scanned" && hasScanned && <Button onClick={onReviewScanned}>
        <ArrowRight size={14} aria-hidden="true" /> Review scanned tickers
      </Button>}
    </div>
    <ScanPlaybooksPane active={active} posture={posture} />
  </div>;
}

export function Setups({ pool, open, market, onAskAboutSetup, onInspectSymbol }: {
  pool: CandidatePool; open: OpenCandidate; market: IdeasMarket; onAskAboutSetup?: AskAboutSetup; onInspectSymbol?: (symbol: string | null) => void;
}) {
  const [limit, setLimit] = useState(batchSize);
  const [filter, setFilter] = useState<SetupResultFilter>("matches");
  const [selectedConid, setSelectedConid] = useState<number | null>(null);
  const scan = useSetupScan(pool, limit, market);
  const scanRows = buildSetupScanRows(scan.scanned, scan.rows, scan.nearMisses, scan.active);
  const checked = scanRows.filter((row) => row.complete).length;
  const needsData = scanRows.length - checked;
  const unscanned = Math.max(0, pool.items.length - scan.scanned.length);
  const fetching = scan.queries.some((query) => query.isFetching);
  const lastChecked = Math.max(0, ...scan.scanned.filter((item) => item.query.data).map(({ query }) => query.dataUpdatedAt));
  const filteredRows = filterSetupRows(scanRows, filter);
  const activeRow = filteredRows.find((row) => row.candidate.conid === selectedConid) ?? filteredRows[0] ?? null;
  const inspectedSymbol = activeRow?.candidate.symbol ?? null;
  useEffect(() => { onInspectSymbol?.(inspectedSymbol); }, [inspectedSymbol, onInspectSymbol]);
  const showWorkspace = scan.enabled || scanRows.length > 0;
  const heading = useId();
  return <section className="foundation-card setup-scan" aria-labelledby={heading}>
    <div className="setup-scan-header">
      <h2 id={heading}>Matching tickers</h2>
      {scan.enabled && <div className="setup-header-actions">
        <Button onClick={() => scan.queries.forEach((query) => void query.refetch())} disabled={!scan.queries.length || fetching}>Re-check scanned</Button>
        {unscanned > 0 && <Button className="ideas-primary" onClick={() => setLimit(limit + batchSize)}>
          <ArrowRight size={14} aria-hidden="true" /> Scan next {Math.min(batchSize, unscanned)}
        </Button>}
      </div>}
    </div>
    {showWorkspace && <SetupSummaryStrip total={pool.items.length} checked={checked} needsData={needsData} unscanned={unscanned} />}
    {!scan.enabled && <div className="setup-scan-message" role="status">
      <p>{pausedMessage(scan, market.connection, pool.items.length)}</p>
      {lastChecked > 0 && <p>Last checked · {new Date(lastChecked).toLocaleDateString()}</p>}
    </div>}
    {scan.connected && scan.settings.error && <div className="setup-scan-message" role="status">
      <p>Playbook settings unavailable. {errorText(scan.settings.error)}</p>
    </div>}
    {showWorkspace && <SetupFilterBar filter={filter} onFilter={setFilter} matches={scan.rows.length}
      near={scan.nearMisses.length} scanned={scanRows.length} />}
    {showWorkspace && fetching && !scanRows.length && <div className="setup-scan-message" role="status"><p>Checking setups…</p></div>}
    {showWorkspace && !filteredRows.length && (!fetching || scanRows.length > 0) && <SetupEmptySplit
      filter={filter} checked={checked} hasScanned={scanRows.length > 0}
      onReviewScanned={() => setFilter("scanned")} active={scan.active} posture={scan.posture} />}
    {showWorkspace && !!filteredRows.length && activeRow && <div className="setup-workspace">
      <SetupTickerList rows={filteredRows} selectedConid={activeRow.candidate.conid} onSelect={setSelectedConid} />
      <SetupDetailsPane row={activeRow} active={scan.active} posture={scan.posture} open={open} onAskAboutSetup={onAskAboutSetup} />
    </div>}
  </section>;
}

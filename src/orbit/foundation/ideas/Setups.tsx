import { useId, useState } from "react";
import { useQueries, useQuery } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import type { IdeasMarket } from "./useIdeasMarket";
import type { NearMissResult, SetupEvaluation, SetupResult } from "@/types/ideaSetup";
import { CatalystBadge } from "../components/CatalystBadge";
import { analysisKey, errorText, ideasApi, playbookNames, valueText, type Analysis, type Candidate, type CandidatePool, type PlaybookId } from "./api";
import { nearMissResults, setupCoverage, setupEvidence, setupPlaybookOrder, setupResults } from "./setupResults";
import { createConcurrencyLimiter } from "./requestQueue";

const batchSize = 10;
const limitAnalysis = createConcurrencyLimiter(6);
type OpenCandidate = (name: Candidate, compare?: boolean) => void;

type PendingEntry = { conid: number; resolve: (value: Analysis) => void; reject: (err: unknown) => void };
let pendingBatch: PendingEntry[] = [];
let batchTimer: ReturnType<typeof setTimeout> | null = null;

async function flushAnalysisBatch() {
  const entries = pendingBatch;
  pendingBatch = [];
  batchTimer = null;
  const conids = Array.from(new Set(entries.map((e) => e.conid)));
  if (conids.length === 1) {
    try {
      const result = await limitAnalysis(() => ideasApi.analysis(conids[0]));
      entries.forEach((e) => e.resolve(result));
    } catch (err) {
      entries.forEach((e) => e.reject(err));
    }
    return;
  }
  try {
    const response = await ideasApi.analysisBatch(conids);
    for (const entry of entries) {
      const item = response.items[String(entry.conid)];
      if (item) entry.resolve(item);
      else entry.reject(new Error(response.errors[String(entry.conid)] ?? "Analysis unavailable"));
    }
  } catch {
    await Promise.all(entries.map(async (entry) => {
      try {
        entry.resolve(await limitAnalysis(() => ideasApi.analysis(entry.conid)));
      } catch (err) {
        entry.reject(err);
      }
    }));
  }
}

function enqueueBatchAnalysis(conid: number): Promise<Analysis> {
  return new Promise((resolve, reject) => {
    pendingBatch.push({ conid, resolve, reject });
    if (batchTimer === null) batchTimer = setTimeout(() => { void flushAnalysisBatch(); }, 10);
  });
}

function useSetupScan(pool: CandidatePool, limit: number, market: IdeasMarket) {
  const connected = market.connection === "connected";
  const settings = useQuery({ queryKey: ["ideas", "playbooks"], queryFn: ideasApi.playbooks, enabled: connected });
  const posture = market.assessment.data?.posture;
  const playbooks = settings.data;
  const off = posture && playbooks ? setupPlaybookOrder.filter((id) => !playbooks[id].postures.includes(posture)) : [];
  const active = setupPlaybookOrder.filter((id) => !off.includes(id));
  const enabled = connected && !!posture && !market.assessment.isError && active.length > 0;
  const candidates = pool.items.slice(0, limit);
  const queries = useQueries({ queries: candidates.map((item) => ({
    queryKey: [...analysisKey, item.conid], queryFn: () => enqueueBatchAnalysis(item.conid),
    staleTime: 60_000, retry: false, enabled,
  })) });
  const scanned = candidates.map((candidate, index) => {
    const query = queries[index];
    return { candidate, query, coverage: setupCoverage(query.data, active) };
  });
  const analyses = queries.map((query) => query.data);
  const rows = setupResults(candidates, analyses, active);
  const nearMisses = nearMissResults(candidates, analyses, active);
  const missing = scanned.filter(({ query, coverage }) => coverage === "unavailable" && (!!query.data || query.isError));
  const incomplete = scanned.filter(({ query, coverage }) => coverage === "incomplete"
    || (coverage !== "unavailable" && query.data?.playbooks.some((playbook) => active.includes(playbook.id) && playbook.match === null)));
  return { active, connected, enabled, incomplete, missing, nearMisses, off, posture, queries, rows, scanned, settings };
}

function scanMessage(scan: ReturnType<typeof useSetupScan>, connection: IdeasMarket["connection"], size: number, checked: number) {
  if (connection === "checking") return "Waiting for broker status.";
  if (!scan.connected) return "Scan paused until the paper broker connects.";
  if (!size) return "Add a local watchlist or open Leaders to find tickers to scan.";
  if (!scan.posture) return "Waiting for completed-session market evidence.";
  if (!scan.active.length) return "No playbooks are active for this market stance.";
  if (scan.queries.some((query) => query.isFetching)) return "Checking setups…";
  if (!scan.enabled || !checked) return "There isn’t enough price data to evaluate these tickers.";
  return "No matches among the tickers with enough data.";
}

export function Setups({ pool, open, market }: { pool: CandidatePool; open: OpenCandidate; market: IdeasMarket }) {
  const [limit, setLimit] = useState(batchSize);
  const scan = useSetupScan(pool, limit, market);
  const evaluated = scan.scanned.filter((item) => item.coverage === "evaluated");
  const lastChecked = Math.max(0, ...evaluated.map(({ query }) => query.dataUpdatedAt));
  const unscanned = Math.max(0, pool.items.length - limit);
  const heading = useId();
  return <section className="foundation-card setup-scan" aria-labelledby={heading}>
    <div className="setup-scan-header">
      <div><h2 id={heading}>Matching tickers</h2>
        {scan.enabled && (evaluated.length > 0 || scan.missing.length > 0 || scan.incomplete.length > 0) && <p role="status">
          {scan.rows.length} {scan.rows.length === 1 ? "match" : "matches"} · {evaluated.length} of {pool.items.length} checked
        </p>}</div>
      {scan.enabled && <Button onClick={() => scan.queries.forEach((query) => void query.refetch())} disabled={!scan.queries.length || scan.queries.some((query) => query.isFetching)}>Re-check setups</Button>}
    </div>
    {(!scan.enabled || !scan.rows.length) && <div className="setup-scan-message" role="status">
      <p>{scanMessage(scan, market.connection, pool.items.length, evaluated.length)}</p>
      {!scan.enabled && lastChecked > 0 && <p>Last checked · {new Date(lastChecked).toLocaleDateString()}</p>}
    </div>}
    {scan.connected && scan.settings.error && <div className="setup-scan-message" role="status"><p>Playbook settings unavailable. {errorText(scan.settings.error)}</p></div>}
    {scan.enabled && !!scan.missing.length && <details className="setup-scan-message">
      <summary>{scan.missing.length === 1 ? "1 ticker couldn’t be checked" : `${scan.missing.length} tickers couldn’t be checked`}</summary>
      <ul>{scan.missing.map(({ candidate, query }) => <li key={candidate.conid}>{candidate.symbol} · {query.error ? errorText(query.error) : "Price history unavailable"}</li>)}</ul>
    </details>}
    {!!scan.rows.length && <div className="setup-results">
      <div className="setup-heading" aria-hidden="true"><span>Ticker</span><span>Matched playbook and reason</span><span>Actions</span></div>
      {scan.rows.map((row) => <SetupRow key={row.candidate.conid} row={row} open={open} />)}
    </div>}
    {!!scan.nearMisses.length && <div className="setup-results near-miss-results" aria-label="Almost Ready (1 rule away)">
      <h3>Almost Ready (1 rule away)</h3>
      {scan.nearMisses.map((item) => <NearMissRow key={item.candidate.conid} item={item} open={open} />)}
    </div>}
    {scan.enabled && <ScanDetails scan={scan} open={open} />}
    {scan.enabled && unscanned > 0 && <div className="setup-scan-message"><Button onClick={() => setLimit(limit + batchSize)}>Evaluate next {Math.min(batchSize, unscanned)} names</Button></div>}
  </section>;
}

function SetupRow({ row, open }: { row: SetupResult; open: OpenCandidate }) {
  const id = useId();
  const [expanded, setExpanded] = useState(false);
  const { candidate, matches: [first, ...more] } = row;
  const evidence = setupEvidence(first);
  return <article className="setup-row" aria-label={candidate.symbol}>
    <button className="setup-ticker" type="button" aria-label={`Open ${candidate.symbol} chart`} onClick={() => open(candidate)}>{candidate.symbol} <span aria-hidden="true">↗</span></button>
    <div className="setup-reason"><strong>{playbookNames[first.id]}</strong><span>{evidence.reason}</span><CatalystBadge conid={candidate.conid} symbol={candidate.symbol} compact /></div>
    <div className="setup-actions">
      <button type="button" aria-label={`Compare ${candidate.symbol}`} onClick={() => open(candidate, true)}>Compare</button>
      <button type="button" className={more.length ? "setup-more" : undefined} aria-expanded={expanded} aria-controls={id} onClick={() => setExpanded(!expanded)}>
        {expanded ? "Show less" : more.length ? `+${more.length} more` : "Evidence"}
      </button>
    </div>
    <div className="setup-reveal" id={id} data-expanded={expanded} inert={!expanded}>
      <div className="setup-reveal-clip"><div className="setup-evidence">
        <h3>{playbookNames[first.id]}</h3>
        <p>{evidence.reason}</p>
        {!!evidence.metrics.length && <dl className="setup-metrics">
          {evidence.metrics.map((metric) => <div className={metric.reference ? "setup-reference" : undefined} key={metric.label}><dt>{metric.label}</dt><dd>{metric.value}</dd></div>)}
        </dl>}
        {!!more.length && <div className="setup-other-matches"><h3>Other matching playbooks</h3>
          {more.map((match) => <div className="setup-reason" key={match.id}><strong>{playbookNames[match.id]}</strong><span>{setupEvidence(match).reason}</span></div>)}
        </div>}
        <details><summary>Rule checks</summary>{[first, ...more].map((match) => <RuleChecks key={match.id} evaluation={match} />)}</details>
      </div></div>
    </div>
  </article>;
}

function NearMissRow({ item, open }: { item: NearMissResult; open: OpenCandidate }) {
  return <article className="setup-row" aria-label={`${item.candidate.symbol} almost ready`}>
    <button className="setup-ticker" type="button" aria-label={`Open ${item.candidate.symbol} chart`} onClick={() => open(item.candidate)}>{item.candidate.symbol} <span aria-hidden="true">↗</span></button>
    <div className="setup-reason">
      <strong>{playbookNames[item.evaluation.id]}{item.proximityPct !== null ? ` · ${item.proximityPct.toFixed(1)}% away` : ""}</strong>
      <span>{item.missingSummary}</span>
      <CatalystBadge conid={item.candidate.conid} symbol={item.candidate.symbol} compact />
    </div>
    <div className="setup-actions">
      <button type="button" onClick={() => open(item.candidate, true)}>Compare</button>
      <button type="button" onClick={() => open(item.candidate)}>Chart</button>
    </div>
  </article>;
}

function ScanDetails({ scan, open }: { scan: ReturnType<typeof useSetupScan>; open: OpenCandidate }) {
  const evaluated = scan.scanned.filter(({ coverage }) => coverage !== "unavailable");
  return <details className="setup-scan-message">
    <summary>Scan details{scan.incomplete.length > 0 && ` · ${scan.incomplete.length} with incomplete evidence`}</summary>
    <p>Candidate pool · Published leaders and local watchlists</p>
    {scan.posture && scan.settings.data
      ? <><p>Active playbooks · {scan.active.map((id) => playbookNames[id]).join(", ") || "None"}</p>
        <p>Off in {scan.posture} · {scan.off.map((id) => playbookNames[id]).join(", ") || "None"}</p></>
      : <p>Active playbooks are unconfirmed until market stance and playbook settings are available.</p>}
    {scan.incomplete.length > 0 && <p>Missing evidence for one or more active playbooks · {scan.incomplete.map(({ candidate }) => candidate.symbol).join(", ")}</p>}
    {!!evaluated.length && <details><summary>Inspect ticker evaluations</summary>{evaluated.map(({ candidate, query }) =>
      query.data && <TickerEvaluation key={candidate.conid} candidate={candidate} analysis={query.data} active={scan.active} open={open} />)}</details>}
  </details>;
}

function TickerEvaluation({ candidate, analysis, active, open }: { candidate: Candidate; analysis: Analysis; active: PlaybookId[]; open: OpenCandidate }) {
  return <details><summary>{candidate.symbol}</summary>
    <div className="ideas-row"><Button onClick={() => open(candidate)}>Chart {candidate.symbol}</Button><Button onClick={() => open(candidate, true)}>Compare {candidate.symbol}</Button></div>
    <p>{analysis.coverage.daily} daily / {analysis.coverage.weekly} weekly completed bars · All-time-high coverage {analysis.coverage.ath}</p>
    {analysis.playbooks.map((match) => <RuleChecks key={match.id} evaluation={match} off={!active.includes(match.id)} />)}
  </details>;
}

function RuleChecks({ evaluation, off }: { evaluation: SetupEvaluation; off?: boolean }) {
  const outcome = off ? "Off in this market" : evaluation.match === true ? "Matched" : evaluation.match === false ? "Did not match" : "Needs data";
  return <details className="setup-rule-checks">
    <summary>{playbookNames[evaluation.id]} · {outcome}</summary>
    <dl>{evaluation.rules.map((rule) => <div key={rule.rule}>
      <dt>{rule.rule.replace(/_/g, " ")}</dt>
      <dd>{rule.pass === null ? "Unavailable" : rule.pass ? "Pass" : "Fail"} · Observed {valueText(rule.value)} · Required {valueText(rule.required)}</dd>
    </div>)}</dl>
  </details>;
}

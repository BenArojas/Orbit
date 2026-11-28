import { useId, useState } from "react";
import { useQueries, useQuery } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { parallaxApi } from "@/modules/parallax/api";
import type { SetupEvaluation, SetupResult } from "@/types/ideaSetup";
import { analysisKey, errorText, ideasApi, playbookNames, valueText, type Analysis, type Candidate, type CandidatePool, type PlaybookId } from "./api";
import { setupEvidence, setupPlaybookOrder, setupResults } from "./setupResults";

const batchSize = 10;
type OpenCandidate = (name: Candidate, compare?: boolean) => void;

function useSetupScan(pool: CandidatePool, limit: number) {
  const market = useQuery({ queryKey: ["ideas", "market"], queryFn: () => parallaxApi.marketAssessment(), staleTime: 60_000, retry: false });
  const settings = useQuery({ queryKey: ["ideas", "playbooks"], queryFn: ideasApi.playbooks });
  const candidates = pool.items.slice(0, limit);
  const queries = useQueries({ queries: candidates.map((item) => ({ queryKey: [...analysisKey, item.conid], queryFn: () => ideasApi.analysis(item.conid), staleTime: 60_000, retry: false })) });
  const posture = market.data?.posture;
  const playbooks = settings.data;
  const off = posture && playbooks ? setupPlaybookOrder.filter((id) => !playbooks[id].postures.includes(posture)) : [];
  const active = setupPlaybookOrder.filter((id) => !off.includes(id));
  const scanned = candidates.map((candidate, index) => ({ candidate, query: queries[index] }));
  const rows = setupResults(candidates, queries.map((query) => query.data), active);
  const missing = scanned.filter(({ query }) => !query.data && query.isError);
  const incomplete = scanned.filter(({ query }) => query.data?.playbooks.some((playbook) => active.includes(playbook.id) && playbook.match === null));
  return { active, incomplete, market, missing, off, posture, queries, rows, scanned, settings };
}

export function Setups({ pool, open }: { pool: CandidatePool; open: OpenCandidate }) {
  const [limit, setLimit] = useState(batchSize);
  const scan = useSetupScan(pool, limit);
  const checked = scan.queries.filter((query) => query.data).length;
  const pending = scan.queries.some((query) => !query.data && query.isPending);
  const unscanned = Math.max(0, pool.items.length - limit);
  const heading = useId();
  return <section className="foundation-card setup-scan" aria-labelledby={heading}>
    <div className="setup-scan-header">
      <div><h2 id={heading}>Matching tickers</h2><p role="status">{scan.rows.length} {scan.rows.length === 1 ? "match" : "matches"} · {checked} of {pool.items.length} checked</p></div>
      <Button onClick={() => scan.queries.forEach((query) => void query.refetch())} disabled={!scan.queries.length || scan.queries.some((query) => query.isFetching)}>Re-check setups</Button>
    </div>
    {scan.market.error && <p className="setup-scan-message" role="status">Market stance unavailable. {errorText(scan.market.error)}</p>}
    {scan.settings.error && <p className="setup-scan-message" role="status">Playbook settings unavailable. {errorText(scan.settings.error)}</p>}
    {!!scan.missing.length && <details className="setup-scan-message">
      <summary>{scan.missing.length === 1 ? "1 ticker couldn’t be checked" : `${scan.missing.length} tickers couldn’t be checked`}</summary>
      <ul>{scan.missing.map(({ candidate, query }) => <li key={candidate.conid}>{candidate.symbol} · {errorText(query.error)}</li>)}</ul>
    </details>}
    {!scan.rows.length && <p className="setup-scan-message">
      {pool.items.length ? pending ? "Checking setups…" : checked === 0 ? "Setup results are unavailable." : "No confirmed matches among the tickers checked." : "Add a local watchlist or refresh Leaders to evaluate setups."}
    </p>}
    {!!scan.rows.length && <div className="setup-results">
      <div className="setup-heading" aria-hidden="true"><span>Ticker</span><span>Matched playbook and reason</span><span>Actions</span></div>
      {scan.rows.map((row) => <SetupRow key={row.candidate.conid} row={row} open={open} />)}
    </div>}
    <ScanDetails scan={scan} open={open} />
    {unscanned > 0 && <div className="setup-scan-message"><Button onClick={() => setLimit(limit + batchSize)}>Evaluate next {Math.min(batchSize, unscanned)} names</Button></div>}
  </section>;
}

function SetupRow({ row, open }: { row: SetupResult; open: OpenCandidate }) {
  const id = useId();
  const [expanded, setExpanded] = useState(false);
  const { candidate, matches: [first, ...more] } = row;
  const evidence = setupEvidence(first);
  return <article className="setup-row" aria-label={candidate.symbol}>
    <button className="setup-ticker" type="button" aria-label={`Open ${candidate.symbol} chart`} onClick={() => open(candidate)}>{candidate.symbol} <span aria-hidden="true">↗</span></button>
    <div className="setup-reason"><strong>{playbookNames[first.id]}</strong><span>{evidence.reason}</span></div>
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

function ScanDetails({ scan, open }: { scan: ReturnType<typeof useSetupScan>; open: OpenCandidate }) {
  const evaluated = scan.scanned.filter(({ query }) => query.data);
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

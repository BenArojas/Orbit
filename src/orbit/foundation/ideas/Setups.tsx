import { useState } from "react";
import { useQueries, useQuery } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { parallaxApi } from "@/modules/parallax/api";
import { analysisKey, errorText, ideasApi, playbookNames, valueText, type Candidate, type CandidatePool, type PlaybookId } from "./api";

export function Setups({ pool, open }: { pool: CandidatePool; open: (name: Candidate, compare?: boolean) => void }) {
  const [limit, setLimit] = useState(10);
  const market = useQuery({ queryKey: ["ideas", "market"], queryFn: () => parallaxApi.marketAssessment(), staleTime: 60_000, retry: false });
  const settings = useQuery({ queryKey: ["ideas", "playbooks"], queryFn: ideasApi.playbooks });
  const names = pool.items.slice(0, limit);
  const results = useQueries({ queries: names.map((item) => ({ queryKey: [...analysisKey, item.conid], queryFn: () => ideasApi.analysis(item.conid), staleTime: 60_000, retry: false })) });
  const [showOff, setShowOff] = useState(false);
  const posture = market.data?.posture;
  const ids = Object.keys(playbookNames) as PlaybookId[];
  const off = (id: PlaybookId) => posture && settings.data && !settings.data[id].postures.includes(posture);
  const group = (id: PlaybookId) => <section className="foundation-card setup-group" key={id}>
    <div className="ideas-row"><h2>{playbookNames[id]}</h2><span>{off(id) ? `Off in ${posture}` : !posture || !settings.data ? "Posture gate unavailable" : "On today"}</span></div>
    {names.map((item, i) => ({ item, query: results[i], evidence: results[i].data?.playbooks.find((p) => p.id === id) })).filter(({ evidence }) => evidence?.match === true).map(({ item }) => <div className="setup-match ideas-row" key={item.conid}>
      <strong>{item.symbol}</strong><span>Qualifies on completed bars</span><Button onClick={() => open(item)}>Chart {item.symbol}</Button><Button onClick={() => open(item, true)}>Compare {item.symbol}</Button></div>)}
    {!results.some((q) => q.data?.playbooks.some((p) => p.id === id && p.match === true)) && <p>{results.some((q) => q.isPending) ? "Evaluating names…" : "No confirmed matches in the evaluated names."}</p>}
    <details><summary>Inspect evaluations and missing data</summary>
      {names.map((item, i) => {
        const query = results[i]; const evidence = query.data?.playbooks.find((p) => p.id === id);
        return <details className="evaluation" key={item.conid}><summary>{item.symbol} — {query.error ? "Unavailable" : !evidence ? "Evaluating…" : evidence.match === true ? "Qualifies" : evidence.match === null ? "Needs data" : "Does not qualify"}</summary>
          <div className="ideas-row"><Button onClick={() => open(item)}>Chart {item.symbol}</Button><Button onClick={() => open(item, true)}>Compare {item.symbol}</Button></div>
          {query.error && <p>{errorText(query.error)}</p>}
          {query.data && <p>{query.data.coverage.daily} daily / {query.data.coverage.weekly} weekly completed bars. ATH coverage: {query.data.coverage.ath}. RS: top 30 only.</p>}
          <ul>{evidence?.rules.map((rule) => <li key={rule.rule}><strong>{rule.pass === null ? "Unavailable" : rule.pass ? "Pass" : "Fail"}</strong> — {rule.rule.replace(/_/g, " ")}: {valueText(rule.value)}; requires {valueText(rule.required)}</li>)}</ul>
        </details>;
      })}</details>
  </section>;
  return <><div className="ideas-row"><h2>Setups by playbook</h2><Button onClick={() => results.forEach((q) => void q.refetch())}>Re-check setups</Button></div>
    <p>Candidate pool: Fred6725’s published leaders and your local watchlists. {results.filter((q) => q.isSuccess).length} of {pool.items.length} names evaluated; {results.filter((q) => q.isError).length} unavailable.
      Missing published RS means unknown, never lagging. News/earnings confirmation is unavailable.</p>
    {!pool.items.length && <p>Add a local watchlist or refresh Leaders to evaluate setups.</p>}
    {market.error && <p role="status">Market posture unavailable: {errorText(market.error)}</p>}
    {settings.error && <p role="status">Playbook settings unavailable: {errorText(settings.error)}</p>}
    <div className="setup-groups">{ids.filter((id) => !off(id)).map(group)}</div>
    <Button aria-expanded={showOff} onClick={() => setShowOff(!showOff)}>{showOff ? "Hide what's off today" : "Show what's off today"}</Button>
    {showOff && <div className="setup-groups">{ids.filter((id) => off(id)).map(group)}{!ids.some(off) && <p>No playbooks are confirmed off.</p>}</div>}
    {limit < pool.items.length && <Button onClick={() => setLimit(limit + 10)}>Evaluate next {Math.min(10, pool.items.length - limit)} names</Button>}
  </>;
}

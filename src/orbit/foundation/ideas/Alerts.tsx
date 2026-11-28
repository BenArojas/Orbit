import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { parallaxApi } from "@/modules/parallax/api";
import { errorText, type Candidate } from "./api";

export function Alerts({ open }: { open: (name: Candidate) => void }) {
  const client = useQueryClient();
  const rules = useQuery({ queryKey: ["ideas", "alerts", "rules"], queryFn: parallaxApi.getTriggerRules });
  const hits = useQuery({ queryKey: ["ideas", "alerts", "hits"], queryFn: () => parallaxApi.getTriggerHits({ status: "active" }), refetchInterval: 30_000 });
  const change = useMutation({ mutationFn: async ({ id, enabled, dismiss }: { id: number; enabled?: boolean; dismiss?: boolean }) => {
    if (dismiss) await parallaxApi.dismissTriggerHit(id);
    else await parallaxApi.updateTriggerRule(id, { enabled });
  }, onSuccess: () => client.invalidateQueries({ queryKey: ["ideas", "alerts"] }) });
  return <section><div className="ideas-row"><h2>Alerts</h2><Button onClick={() => { void rules.refetch(); void hits.refetch(); }}>Refresh alerts</Button></div>
    <p>Local alerts require Orbit and Gateway to stay connected. Create a price alert with the bell on a chart.</p>
    <h3>Recent hits</h3>{hits.data?.map((hit) => <article className="candidate-row" key={hit.id}><div><strong>{hit.symbol}: {hit.rule_name}</strong><p>{hit.triggered_at}</p></div>
      <Button onClick={() => open({ conid: hit.conid, symbol: hit.symbol, name: null, lists: [], leader: false })}>Chart {hit.symbol}</Button>
      <Button disabled={change.isPending} onClick={() => change.mutate({ id: hit.id, dismiss: true })}>Dismiss hit</Button></article>)}
    {hits.data?.length === 0 && <p>No active alert hits.</p>}
    <h3>Your alert rules</h3>{rules.data?.map((rule) => <article className="candidate-row" key={rule.id}><div><strong>{rule.name}</strong><p>{rule.enabled ? "Enabled" : "Paused"} · {rule.timeframe} · checked every {rule.scan_interval_seconds}s</p></div>
      <Button disabled={change.isPending} onClick={() => change.mutate({ id: rule.id, enabled: !rule.enabled })}>{rule.enabled ? "Pause" : "Resume"} {rule.name}</Button></article>)}
    {rules.data?.length === 0 && <p>No alerts yet.</p>}{[rules.error, hits.error, change.error].filter(Boolean).map((error, i) => <p role="alert" key={i}>{errorText(error)}</p>)}
  </section>;
}

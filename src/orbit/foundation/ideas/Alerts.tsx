import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { parallaxApi } from "@/modules/parallax/api";
import { errorText, type Candidate } from "./api";

export function PriceAlert({ name, initialPrice, close }: { name: Candidate; initialPrice?: number; close: () => void }) {
  const [price, setPrice] = useState(initialPrice?.toFixed(2) ?? "");
  const [direction, setDirection] = useState<"crosses_above" | "crosses_below">("crosses_above");
  const client = useQueryClient();
  const save = useMutation({ mutationFn: () => parallaxApi.createTriggerRule({ name: `${name.symbol} ${direction.replace(/_/g, " ")} ${price}`,
    enabled: true, timeframe: "5m", scan_interval_seconds: 60, watchlist_name: null, conid: name.conid, symbol: name.symbol,
    template_id: null, ibkr_mirror_target: null, conditions: [{ indicator: "close", condition: direction, threshold: Number(price) }] }),
  onSuccess: async () => { await client.invalidateQueries({ queryKey: ["ideas", "alerts"] }); close(); } });
  return <form className="foundation-card price-alert" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
    <h3>Price alert for {name.symbol}</h3><div className="ideas-row"><label>Direction<select aria-label="Alert direction" value={direction} onChange={(e) => setDirection(e.target.value as typeof direction)}><option value="crosses_above">Crosses above</option><option value="crosses_below">Crosses below</option></select></label>
      <label>Price ($)<input aria-label="Alert price" type="number" min="0.00000001" step="any" required value={price} onChange={(e) => setPrice(e.target.value)} /></label>
      <Button type="submit" disabled={save.isPending}>Save price alert</Button><Button type="button" onClick={close}>Cancel alert</Button></div>
    <p>Checks completed 5-minute closes every 60 seconds while Orbit and Gateway are running. No away notification or broker order.</p>{save.error && <p role="alert">{errorText(save.error)}</p>}
  </form>;
}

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

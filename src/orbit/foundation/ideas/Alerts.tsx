import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { Bell, History } from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { parallaxApi, type TriggerHit, type TriggerRule } from "@/modules/parallax/api";
import { errorText, type Candidate } from "./api";
import type { IdeasConnection } from "./useIdeasMarket";

const hitTime = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short", timeZone: "America/New_York" });

function alertTiming(rule: TriggerRule) {
  const mode = (rule as TriggerRule & { evaluation_mode?: "stream" | "polling" }).evaluation_mode;
  if (mode === "stream") return "Live quote stream (<1s)";
  const interval = rule.scan_interval_seconds;
  const cadence = interval % 60 === 0 ? `${interval / 60} min` : `${interval} sec`;
  const frame = rule.timeframe.toLowerCase();
  const bars = frame === "1d" ? "Daily candles" : /^\d+m$/.test(frame) ? `${frame.slice(0, -1)}-minute closes` : rule.timeframe;
  return `${bars} · checks every ${cadence}`;
}

function draftPlanUrl(hit: TriggerHit): string {
  const params = new URLSearchParams({
    draftConid: String(hit.conid),
    draftSymbol: hit.symbol,
    fromAlert: String(hit.id),
  });
  const firstPrice = hit.condition_values?.find((v) => typeof v.actual_value === "number")?.actual_value;
  if (firstPrice != null) params.set("draftPrice", String(firstPrice));
  return `/plans?${params.toString()}`;
}

function HitRow({ hit, open, draftPlan, dismiss, busy }: { hit: TriggerHit; open: (name: Candidate) => void; draftPlan: () => void; dismiss: () => void; busy: boolean }) {
  const time = Date.parse(hit.triggered_at);
  return <article className="alerts-row"><div><strong>{hit.rule_name}</strong><small>{hit.symbol} · {Number.isFinite(time) ? hitTime.format(time) + " ET" : "Time unavailable"}</small></div>
    <div className="alerts-row-actions">
      <Button onClick={draftPlan}>Draft Plan from Alert</Button>
      <Button onClick={() => open({ conid: hit.conid, symbol: hit.symbol, name: null, lists: [], leader: false })}>Chart {hit.symbol}</Button>
      <Button disabled={busy} onClick={dismiss}>Dismiss hit</Button></div></article>;
}

function AlertRule({ rule, connection, toggle, busy }: { rule: TriggerRule; connection: IdeasConnection; toggle: () => void; busy: boolean }) {
  const ready = connection === "connected";
  return <article className="alerts-row"><div><strong>{rule.name}</strong><small>{alertTiming(rule)}</small>
    <span className="alerts-badge" data-state={rule.enabled && ready ? "active" : "muted"}>
      {rule.enabled ? ready ? "Enabled" : connection === "checking" ? "Enabled · checking connection" : "Enabled · offline" : "Paused"}
    </span></div>
    <Button aria-label={`${rule.enabled ? "Pause" : "Resume"} ${rule.name}`} disabled={busy} onClick={toggle}>{rule.enabled ? "Pause" : "Resume"}</Button></article>;
}

export function Alerts({ open, connection }: { open: (name: Candidate) => void; connection: IdeasConnection }) {
  const navigate = useNavigate();
  const client = useQueryClient();
  const rules = useQuery({ queryKey: ["ideas", "alerts", "rules"], queryFn: parallaxApi.getTriggerRules });
  const hits = useQuery({ queryKey: ["ideas", "alerts", "hits"], queryFn: () => parallaxApi.getTriggerHits({ status: "active" }), refetchInterval: 30_000 });
  const change = useMutation({ mutationFn: async (action: { id: number; enabled: boolean } | { hit: number }) => {
    if ("hit" in action) await parallaxApi.dismissTriggerHit(action.hit);
    else await parallaxApi.updateTriggerRule(action.id, { enabled: action.enabled });
  }, onSuccess: () => client.invalidateQueries({ queryKey: ["ideas", "alerts"] }) });
  const offline = connection === "disconnected" || connection === "unavailable";
  return <section className="alerts-workspace" aria-labelledby="alerts-title">
    <h2 id="alerts-title">Alerts</h2>
    {offline && <div className="alerts-notice"><div><strong>Alert checks are waiting for IBKR</strong><p>Your saved rules and recent hits are available.</p></div>
      <Link to="/settings#paper-broker">Paper broker settings</Link></div>}
    <div className="alerts-grid">
      <section className="foundation-card alerts-panel" aria-label="Alert rules"><h3><Bell size={15} aria-hidden="true" />Alert rules</h3>
        {rules.isPending && <p role="status">Loading rules…</p>}
        {rules.error && <p role="alert">{errorText(rules.error)} <Button type="button" onClick={() => void rules.refetch()}>Retry rules</Button></p>}
        {rules.data?.map((rule) => <AlertRule key={rule.id} rule={rule} connection={connection} busy={change.isPending}
          toggle={() => change.mutate({ id: rule.id, enabled: !rule.enabled })} />)}
        {rules.data?.length === 0 && <p>Use the bell on a chart to create a price alert.</p>}
      </section>
      <section className="foundation-card alerts-panel" aria-label="Recent hits"><h3><History size={15} aria-hidden="true" />Recent hits</h3>
        {hits.isPending && <p role="status">Loading hits…</p>}
        {hits.error && <p role="alert">{errorText(hits.error)} <Button type="button" onClick={() => void hits.refetch()}>Retry hits</Button></p>}
        {hits.data?.map((hit) => <HitRow key={hit.id} hit={hit} open={open} draftPlan={() => navigate(draftPlanUrl(hit))} busy={change.isPending} dismiss={() => change.mutate({ hit: hit.id })} />)}
        {hits.data?.length === 0 && <p>No recent hits.</p>}
      </section>
    </div>
    {change.error && <p role="alert">{errorText(change.error)}</p>}
  </section>;
}

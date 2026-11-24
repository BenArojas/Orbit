import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { sidecarRequest } from "@/lib/sidecarClient";
import { playbookNames, type PlaybookId } from "../ideas/api";
import { blockNames, planError, plansApi, type Draft, type OrderState, type Plan, type Size } from "../plans/api";
import { OrderStatus } from "../plans/OrderStatus";
import { SharedRisk } from "../plans/SharedRisk";
import { WatchPrice } from "../plans/WatchPrice";
import { OptionPicker } from "../plans/OptionPicker";
import { RiskAddingButton } from "../safety";
import "../plans/plans.css";

const key = ["plans"] as const;
const blank: Draft = { conid: 0, instrument: "stock", entry: "", trigger: null, stop: null,
  targets: [], risk_budget: "500", horizon: "swing", entry_expires_at: null, playbook: null, watching: false };

function makeIdempotencyKey(plan: Plan, checkedAt?: string) {
  return `orbit-${plan.id.slice(0, 12)}-r${plan.revision}-${(checkedAt ?? String(Date.now())).replace(/[^a-zA-Z0-9]/g, "").slice(-16)}`;
}

function Sizing({ size }: { size: Size }) {
  return <div className="plan-sizing">
    <strong>{size.quantity} shares / contracts</strong>
    <span>Planned risk ${size.planned_risk}</span><span>Entry value ${size.notional}</span>
    <p>{size.risk_description}. This is sizing, not permission to trade.</p>
  </div>;
}

function PlanEditor({ plan, close }: { plan?: Plan; close: () => void }) {
  const client = useQueryClient();
  const [draft, setDraft] = useState<Draft>({ ...blank, ...plan?.draft });
  const [ticker, setTicker] = useState("");
  const [review, setReview] = useState(false);
  const [settled, setSettled] = useState(draft);
  useEffect(() => { const timer = setTimeout(() => setSettled(draft), 300); return () => clearTimeout(timer); }, [draft]);
  const size = useQuery({ queryKey: ["plan-sizing", settled], queryFn: () => plansApi.size(settled),
    enabled: settled.conid > 0 && !!settled.entry && !!settled.risk_budget, retry: false, staleTime: 0 });
  const save = useMutation({
    mutationFn: () => plan ? plansApi.revise(plan, draft) : plansApi.create(draft),
    onSuccess: async () => { await client.invalidateQueries({ queryKey: key }); close(); },
  });
  const resolve = useMutation({
    mutationFn: (symbol: string) => sidecarRequest<{ conid: number }>("GET", `/market/conid/${encodeURIComponent(symbol.trim().toUpperCase())}?sec_type=STK`),
    onSuccess: (value) => { setDraft((current) => ({ ...current, conid: value.conid })); setReview(false); },
  });
  const update = (change: Partial<Draft>) => { setDraft((value) => ({ ...value, ...change })); setReview(false); save.reset(); };
  const sizingCurrent = settled === draft && size.isSuccess && !size.isFetching;
  const fields: { name: string; field: "entry" | "trigger" | "stop" }[] = draft.instrument === "stock"
    ? [{ name: "Entry limit", field: "entry" }, { name: "Breakout trigger (optional)", field: "trigger" }, { name: "Protective stop", field: "stop" }]
    : [{ name: "Option premium limit", field: "entry" }];
  return <section className="foundation-card plan-editor" data-agent-hidden="">
    <h2>{plan ? `Edit revision ${plan.revision}` : "Draft a plan"}</h2>
    <p>No generated trade recommendations. Enter your own prices; Python verifies the contract and calculates size.</p>
    <fieldset disabled={save.isPending || resolve.isPending}>
      {draft.instrument === "option" && !plan && <OptionPicker select={(conid) => update({ conid })} invalidate={() => update({ conid: 0 })} />}
      <div className="plan-fields">
        <label>Instrument<select aria-label="Instrument" disabled={!!plan} value={draft.instrument} onChange={(event) => update({
          instrument: event.target.value as Draft["instrument"], conid: 0, trigger: null, stop: null, targets: [],
        })}><option value="stock">US stock</option><option value="option">Long single-leg option</option></select></label>
        {draft.instrument === "stock" && !plan && <label>Stock ticker
          <input aria-label="Plan stock ticker" value={ticker} onChange={(event) => { setTicker(event.target.value); update({ conid: 0 }); resolve.reset(); }} />
          <Button disabled={!ticker.trim()} onClick={() => resolve.mutate(ticker)}>Resolve stock</Button>
        </label>}
        <label>Verified contract ID<input aria-label="Contract ID" type="number" min="1" step="1" disabled={!!plan || draft.instrument === "stock"}
          value={draft.conid || ""} onChange={(event) => update({ conid: Number(event.target.value) })} /></label>
        <label>Horizon<select aria-label="Horizon" value={draft.horizon} onChange={(event) => update({ horizon: event.target.value as Draft["horizon"] })}>
          <option value="swing">Swing</option><option value="intraday">Intraday</option></select></label>
        <label>Playbook<select aria-label="Plan playbook" value={draft.playbook ?? ""} onChange={(event) => update({ playbook: event.target.value as PlaybookId || null })}>
          <option value="">No playbook selected</option>{Object.entries(playbookNames).map(([id, name]) => <option key={id} value={id}>{name}</option>)}</select></label>
        {fields.map(({ name, field }) => <label key={field}>{name}<input aria-label={name} inputMode="decimal" value={draft[field] ?? ""}
          onChange={(event) => update({ [field]: event.target.value || (field === "entry" ? "" : null) })} /></label>)}
        {draft.instrument === "stock" && <label>Targets (one or two, comma separated)<input aria-label="Plan targets" value={draft.targets.join(",")}
          onChange={(event) => update({ targets: event.target.value ? event.target.value.split(",") : [] })} /></label>}
        <label>Risk budget ($)<input aria-label="Risk budget" inputMode="decimal" value={draft.risk_budget}
          onChange={(event) => update({ risk_budget: event.target.value })} />
          <input aria-label="Risk slider" type="range" min="25" max="1000" step="25" value={draft.risk_budget}
            onChange={(event) => update({ risk_budget: event.target.value })} /></label>
        <label>Entry expiry (optional, UTC)<input aria-label="Entry expiry" placeholder="2026-11-16T20:00:00Z" value={draft.entry_expires_at ?? ""}
          onChange={(event) => update({ entry_expires_at: event.target.value || null })} /></label>
      </div>
      {draft.instrument === "option" && <p>Choose an option or enter its exact contract ID. Only USD 100-share calls/puts are supported. Full premium at risk; no automatic stop, bracket, or target. Close manually.</p>}
      {draft.horizon === "intraday" && <p>Stock time exits use a broker time condition five minutes before the regular close (including early closes). Exact fill time is not guaranteed. Option exits remain manual.</p>}
      <label><input type="checkbox" checked={draft.watching} onChange={(event) => update({ watching: event.target.checked })} /> Watch it, do not trade</label>
      {resolve.error && <p role="alert">{planError(resolve.error)}</p>}
      {size.error && <p role="alert">{planError(size.error)}</p>}
      {sizingCurrent && <><p>Contract: {size.data.symbol ?? draft.conid}{draft.instrument === "option" ? ` · ${size.data.right ?? ""} ${size.data.strike ?? ""} · expiry ${size.data.expiry ?? "unavailable"}` : ""}</p><Sizing size={size.data.sizing} /></>}
      {!sizingCurrent && <p>Sizing unavailable or updating. A connected Gateway is needed to verify the contract and tick size.</p>}
      {review ? <div className="plan-review">
        <h3>Review changes before accepting</h3>
        <dl>{Object.entries(draft).filter(([field, value]) => !plan || JSON.stringify(value) !== JSON.stringify(plan.draft[field as keyof Draft])).map(([field, value]) =>
          <div key={field}><dt>{field.replace(/_/g, " ")}</dt><dd>{plan ? `${JSON.stringify(plan.draft[field as keyof Draft])} → ` : ""}{JSON.stringify(value)}</dd></div>)}</dl>
        <Button disabled={!sizingCurrent} onClick={() => save.mutate()}>{plan ? "Accept revision" : "Save draft"}</Button>
      </div> : <Button disabled={!sizingCurrent} onClick={() => setReview(true)}>Review draft</Button>}
    </fieldset>
    {save.error && <p role="alert">{planError(save.error)} Reload the latest plan before retrying a stale revision.</p>}
    <Button disabled={save.isPending} onClick={close}>Close editor</Button>
  </section>;
}

function PlanCard({ plan, edit }: { plan: Plan; edit: () => void }) {
  const client = useQueryClient();
  const [liveState, setLiveState] = useState<OrderState | undefined>(plan.order_state);
  useEffect(() => { setLiveState(plan.order_state); }, [plan.order_state]);
  const attemptKey = useRef<string | null>(null);

  const preview = useMutation({
    mutationFn: () => plansApi.preview(plan),
    onSuccess: (data) => {
      attemptKey.current = makeIdempotencyKey(plan, data.checked_at);
      if (data.order_state) setLiveState(data.order_state);
    },
  });
  const submit = useMutation({
    mutationFn: () => {
      const idem = attemptKey.current ?? makeIdempotencyKey(plan, preview.data?.checked_at);
      attemptKey.current = idem;
      return plansApi.submit(plan, idem);
    },
    onSuccess: (result) => {
      setLiveState(result.order_state);
      void client.invalidateQueries({ queryKey: key });
    },
    onError: () => {
      void client.invalidateQueries({ queryKey: key });
    },
  });
  const watch = useMutation({ mutationFn: () => plansApi.revise(plan, { ...plan.draft, watching: !plan.draft.watching }),
    onSuccess: () => client.invalidateQueries({ queryKey: key }) });
  const { draft } = plan;
  const orderState = liveState ?? plan.order_state;
  const hasSubmitted = !!orderState && orderState.status !== "not_submitted";
  const actionLabel = draft.instrument === "option"
    ? "Place long option"
    : draft.trigger ? "Arm breakout" : "Place stock plan";
  const holdRevision = `${plan.id}:${plan.revision}:${preview.data?.checked_at ?? ""}:${preview.data?.quote.received_at ?? ""}`;

  return <article className="foundation-card plan-card" data-agent-hidden="">
    <h3>{draft.horizon === "intraday" ? "Intraday" : "Swing"} · {draft.instrument === "option" ? "Option" : "Stock"} · contract {draft.conid}</h3>
    <p>Revision {plan.revision} · {draft.playbook ? playbookNames[draft.playbook] : "No playbook"}</p>
    <p>Budget ${draft.risk_budget} · limit ${draft.entry}{draft.trigger && ` · trigger $${draft.trigger}`}</p>
    {draft.instrument === "stock" ? <p>Stop ${draft.stop} · targets {draft.targets.map((t) => `$${t}`).join(" / ")}</p>
      : <p>Full premium at risk. Manual exit only; no bracket, automatic stop, or automatic target.</p>}
    <div className="plan-actions">
      <Button disabled={hasSubmitted} onClick={edit}>Edit plan</Button>
      <Button disabled={watch.isPending || hasSubmitted} onClick={() => watch.mutate()}>{draft.watching ? "Stop watching" : "Watch it"}</Button>
      <Button disabled={preview.isPending || hasSubmitted} onClick={() => preview.mutate()}>Check preflight</Button>
    </div>
    {watch.error && <p role="alert">{planError(watch.error)}</p>}
    {draft.watching && !hasSubmitted && <WatchPrice plan={plan} />}
    {preview.error && <p role="alert">{planError(preview.error)}</p>}
    {preview.data && !hasSubmitted && <section aria-label="Preflight console" className="plan-console">
      <h3>Preflight snapshot</h3>
      <Sizing size={preview.data.sizing} />
      <p>{preview.data.market_data_type === "delayed" ? "Delayed" : preview.data.market_data_type} data · {preview.data.quote.freshness} when checked · {preview.data.quote.received_at ?? "timestamp unavailable"}</p>
      {preview.data.blocks.length
        ? <ul>{preview.data.blocks.map((block) => <li key={block}>{blockNames[block] ?? block}</li>)}</ul>
        : <p>Preflight checks passed. Hold 0.4 s to submit revision {plan.revision} to your paper account; guards re-check at send time.</p>}
      <details><summary>{draft.instrument === "option" ? "Single-leg long option order" : "Parent-linked stock order graph"}</summary><ul>{preview.data.legs.map((leg) =>
        <li key={leg.role}>{leg.role}: {leg.quantity} · {leg.order_type} · {leg.tif}{leg.time_condition && ` · ${leg.time_condition}`}</li>)}</ul></details>
      <div className="plan-actions">
        {preview.data.eligible && !submit.isPending
          ? <RiskAddingButton label={actionLabel} revision={holdRevision} onAction={() => submit.mutate()} />
          : <Button disabled>{submit.isPending ? "Submitting…" : "Blocked by guardrails"}</Button>}
      </div>
      {submit.error && <p role="alert">{planError(submit.error)}</p>}
    </section>}
    {!preview.data && !hasSubmitted && (
      <div className="plan-actions"><Button disabled>Check preflight before placing</Button></div>
    )}
    {orderState && <OrderStatus plan={plan} state={orderState} onUpdate={setLiveState} />}
  </article>;
}

export default function Plans() {
  const plans = useQuery({ queryKey: key, queryFn: plansApi.list, retry: false });
  const guardCheck = useMutation({
    mutationFn: plansApi.checkArmedGuardrails,
    onSuccess: () => void plans.refetch(),
  });
  const [editing, setEditing] = useState<Plan | "new" | null>(null);
  const draftable = (plans.data?.items ?? []).filter((p) => !p.order_state || p.order_state.status === "not_submitted");
  return <div className="workspace-content plans-workspace">
    <header className="screen-heading"><h1>A plan before a trade.</h1><p>Save your entry, risk, and exits. Watching and preflight never send orders; placing requires a 0.4 s human hold and fresh paper-account guard checks.</p></header>
    <p id="hold-help" className="sr-only">Hold the mouse button, Space, or Enter for 400 milliseconds to confirm a risk-adding paper order. Releasing, losing focus, or changing the plan cancels the hold.</p>
    <div className="plan-actions" data-agent-hidden="">
      <Button onClick={() => setEditing("new")}>New plan</Button>
      <Button onClick={() => { setEditing(null); void plans.refetch(); }}>Reload plans</Button>
      <Button disabled={guardCheck.isPending} onClick={() => guardCheck.mutate()}>Check armed guardrails</Button>
    </div>
    {guardCheck.error && <p role="alert">{planError(guardCheck.error)}</p>}
    {guardCheck.data?.message && <p role="alert">{guardCheck.data.message}</p>}
    {plans.error && <p role="alert">{planError(plans.error)}</p>}
    {plans.isPending && <p>Loading saved plans…</p>}
    {editing && <PlanEditor key={editing === "new" ? "new" : `${editing.id}:${editing.revision}`} plan={editing === "new" ? undefined : editing} close={() => setEditing(null)} />}
    {draftable.length > 0 && <SharedRisk key={`risk:${draftable.map((plan) => `${plan.id}:${plan.revision}`).join(",")}`} plans={draftable} />}
    {[false, true].map((watching) => <section key={String(watching)} aria-label={watching ? "Plans you're watching" : "Draft plans"}>
      <h2>{watching ? "Plans you're watching" : "Draft plans"}</h2>
      <div className="plan-grid">{plans.data?.items.filter((plan) => !!plan.draft.watching === watching).map((plan) =>
        <PlanCard key={`${plan.id}:${plan.revision}`} plan={plan} edit={() => setEditing(plan)} />)}</div>
      {!plans.isPending && !plans.error && !plans.data?.items.some((plan) => !!plan.draft.watching === watching) && <p>No {watching ? "watched" : "draft"} plans yet.</p>}
    </section>)}
    <p>Paper account only. Watching checks prices only while Plans is open; no away notifications. Options are single-leg long entries with manual exits only.</p>
  </div>;
}

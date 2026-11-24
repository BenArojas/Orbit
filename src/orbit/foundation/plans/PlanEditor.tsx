import { Button } from "@ui-sdk/react/button";
import { playbookNames, type PlaybookId } from "../ideas/api";
import { planError, type Draft, type Plan } from "./api";
import { OptionPicker } from "./OptionPicker";
import { Sizing } from "./Sizing";
import { usePlanDraft } from "./usePlanDraft";

export function PlanEditor({ plan, close }: { plan?: Plan; close: () => void }) {
  const state = usePlanDraft(plan, close);
  const { draft, size, save, resolve, update, sizingCurrent } = state;
  return <section className="foundation-card plan-editor" data-agent-hidden="">
    <h2>{plan ? `Edit revision ${plan.revision}` : "Draft a plan"}</h2>
    <p>No generated trade recommendations. Enter your own prices; Python verifies the contract and calculates size.</p>
    <fieldset disabled={save.isPending || resolve.isPending}>
      {draft.instrument === "option" && !plan && <OptionPicker select={(conid) => update({ conid })} invalidate={() => update({ conid: 0 })} />}
      <PlanFields plan={plan} state={state} />
      {draft.instrument === "option" && <p>Choose an option or enter its exact contract ID. Only USD 100-share calls/puts are supported. Full premium at risk; no automatic stop, bracket, or target. Close manually.</p>}
      {draft.horizon === "intraday" && <p>Stock time exits use a broker time condition five minutes before the regular close (including early closes). Exact fill time is not guaranteed. Option exits remain manual.</p>}
      <label><input type="checkbox" checked={draft.watching} onChange={(event) => update({ watching: event.target.checked })} /> Watch it, do not trade</label>
      {resolve.error && <p role="alert">{planError(resolve.error)}</p>}
      {size.error && <p role="alert">{planError(size.error)}</p>}
      {sizingCurrent && <><p>Contract: {size.data!.symbol ?? draft.conid}{draft.instrument === "option" ? ` · ${size.data!.right ?? ""} ${size.data!.strike ?? ""} · expiry ${size.data!.expiry ?? "unavailable"}` : ""}</p><Sizing size={size.data!.sizing} /></>}
      {!sizingCurrent && <p>Sizing unavailable or updating. A connected Gateway is needed to verify the contract and tick size.</p>}
      <PlanReview plan={plan} state={state} />
    </fieldset>
    {save.error && <p role="alert">{planError(save.error)} Reload the latest plan before retrying a stale revision.</p>}
    <Button disabled={save.isPending} onClick={close}>Close editor</Button>
  </section>;
}


function PlanFields({ plan, state }: { plan?: Plan; state: ReturnType<typeof usePlanDraft> }) {
  const { draft, ticker, setTicker, resolve, update, fields } = state;
  return <div className="plan-fields">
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
      </div>;
}

function PlanReview({ plan, state }: { plan?: Plan; state: ReturnType<typeof usePlanDraft> }) {
  const { draft, review, sizingCurrent, save, setReview } = state;
  return <>
      {review ? <div className="plan-review">
        <h3>Review changes before accepting</h3>
        <dl>{Object.entries(draft).filter(([field, value]) => !plan || JSON.stringify(value) !== JSON.stringify(plan.draft[field as keyof Draft])).map(([field, value]) =>
          <div key={field}><dt>{field.replace(/_/g, " ")}</dt><dd>{plan ? `${JSON.stringify(plan.draft[field as keyof Draft])} → ` : ""}{JSON.stringify(value)}</dd></div>)}</dl>
        <Button disabled={!sizingCurrent} onClick={() => save.mutate()}>{plan ? "Accept revision" : "Save draft"}</Button>
      </div> : <Button disabled={!sizingCurrent} onClick={() => setReview(true)}>Review draft</Button>}
  </>;
}

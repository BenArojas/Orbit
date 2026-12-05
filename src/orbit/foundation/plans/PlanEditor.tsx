import { useCallback } from "react";
import { Button } from "@ui-sdk/react/button";
import { GitFork } from "lucide-react";
import { CatalystBadge } from "../components/CatalystBadge";
import { Picker } from "../components/Picker";
import { playbookNames, type PlaybookId } from "../ideas/api";
import { PlanCorrelationWarning } from "./PlanCorrelationWarning";
import { planError, type Plan } from "./api";
import { OptionPicker } from "./OptionPicker";
import { usePlanDraft } from "./usePlanDraft";

type State = ReturnType<typeof usePlanDraft>;

export function PlanEditor({ plan, close }: { plan?: Plan; close: () => void }) {
  const state = usePlanDraft(plan, close);
  const { draft, save, update, sizingCurrent } = state;
  const select = useCallback((conid: number) => update({ conid }), [update]);
  const contract = state.size.data;
  return <form className="foundation-card option-editor" data-agent-hidden="" aria-label="Option plan"
    onSubmit={(event) => { event.preventDefault(); if (sizingCurrent && !save.isPending) save.mutate(); }}>
    <header className="option-editor-heading"><h2><span className="plan-type-icon option"><GitFork aria-hidden="true" size={18} /></span>
      {plan ? "Edit option plan" : "Plan an option"}</h2><Button type="button" disabled={save.isPending} onClick={close}>Close editor</Button></header>
    {draft.conid > 0 && <><CatalystBadge conid={draft.conid} symbol={contract?.symbol ?? undefined} /><PlanCorrelationWarning conid={draft.conid} /></>}
    <fieldset disabled={save.isPending} className="option-editor-grid">
      <section className="option-editor-section"><h3>Contract</h3>
        {!plan && <OptionPicker select={select} invalidate={() => select(0)} />}
        {plan && <div className="option-summary"><strong>{contract?.symbol ?? `Contract ${draft.conid}`}
          {contract?.expiry && ` · ${contract.expiry} · $${contract.strike} ${contract.right ?? ""}`}</strong></div>}
        {!plan && <details className="plan-disclosure option-contract-id"><summary>Enter contract ID manually</summary>
          <label>Contract ID<input type="number" min="1" step="1" value={draft.conid || ""}
            onChange={(event) => select(Number(event.target.value))} /></label></details>}
      </section>
      <section className="option-editor-section"><h3>Premium and risk</h3>
        <div className="option-premium-fields">
          <label>Option premium limit<input inputMode="decimal" value={draft.entry} onChange={(event) => update({ entry: event.target.value })} /></label>
          <label>Risk budget ($)<input aria-label="Risk budget" inputMode="decimal" value={draft.risk_budget}
            onChange={(event) => update({ risk_budget: event.target.value })} /></label>
        </div>
        <OptionEstimate state={state} />
        <OptionPlanSettings state={state} />
      </section>
    </fieldset>
    {save.error && <p role="alert">{planError(save.error)}</p>}
    <footer><Button type="submit" className="plans-new" disabled={!sizingCurrent || save.isPending}>
      {save.isPending ? "Saving…" : plan ? "Save changes" : "Save draft"}</Button></footer>
  </form>;
}

function OptionEstimate({ state }: { state: State }) {
  const { draft, size, sizingCurrent } = state;
  const sizing = sizingCurrent ? size.data?.sizing : undefined;
  return <div className="option-summary" role="status">
    {sizing ? <strong>{sizing.quantity} {sizing.quantity === 1 ? "contract" : "contracts"} · ${sizing.planned_risk} at risk</strong>
      : size.error ? <span role="alert">{planError(size.error)}</span>
      : <span>{draft.conid && draft.entry ? "Calculating size…" : "Select a contract and enter your premium to calculate size."}</span>}
    <span>Full premium at risk. Close manually.</span>
  </div>;
}

function OptionPlanSettings({ state: { draft, update } }: { state: State }) {
  return <details className="plan-disclosure"><summary>Plan options</summary>
    <div className="option-premium-fields">
      <Picker label="Trade horizon" value={draft.horizon} onChange={(horizon) => update({ horizon })}
        groups={[{ items: [{ value: "swing", label: "Swing" }, { value: "intraday", label: "Intraday" }] }]} />
      <Picker label="Playbook" value={draft.playbook ?? ""} onChange={(value) => update({ playbook: value || null })}
        groups={[{ items: [{ value: "", label: "No playbook" }, ...Object.entries(playbookNames).map(([value, label]) => ({ value: value as PlaybookId, label }))] }]} />
    </div>
    <label>Entry expiry (optional, UTC)<input value={draft.entry_expires_at ?? ""}
      onChange={(event) => update({ entry_expires_at: event.target.value || null })} /></label>
    <label className="option-watch"><input type="checkbox" checked={draft.watching}
      onChange={(event) => update({ watching: event.target.checked })} />Watch plan</label>
    {draft.watching && <p>Checks prices while Plans is open.</p>}
  </details>;
}

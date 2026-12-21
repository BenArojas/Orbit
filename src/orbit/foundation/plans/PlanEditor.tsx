import { useVisibleControls } from "../agent/useVisibleControls";
import { useCallback, useRef, useState } from "react";
import { Button } from "@ui-sdk/react/button";
import { GitFork, MessageSquare } from "lucide-react";
import type { OptionContract } from "@/types/optionPicker";
import { useWorkspaceReview } from "../agent/useAgentReviewWorkspace";
import { optionDraftFindings } from "./domain/draftReview";
import { CatalystBadge } from "../components/CatalystBadge";
import { Picker } from "../components/Picker";
import { playbookNames, type PlaybookId } from "../ideas/api";
import { PlanCorrelationWarning } from "./PlanCorrelationWarning";
import { planError, type Plan } from "./api";
import { OptionContractSection } from "./OptionContractSection";
import { OptionEntryExpiry } from "./OptionEntryExpiry";
import { formatUsd } from "./optionDisplay";
import { usePlanDraft } from "./usePlanDraft";

type State = ReturnType<typeof usePlanDraft>;

export function PlanEditor({ plan, close }: { plan?: Plan; close: () => void }) {
  const state = usePlanDraft(plan, close);
  const [picked, setPicked] = useState<OptionContract | undefined>(undefined);
  const lastAutoEntry = useRef<string | null>(null);
  const { draft, save, update, sizingCurrent } = state;
  const entryRef = useRef(draft.entry);
  entryRef.current = draft.entry;
  const select = useCallback((conid: number) => update({ conid }), [update]);
  const fillPremium = useCallback((entry: string, auto = false) => {
    if (auto && entryRef.current.trim() && entryRef.current !== lastAutoEntry.current) return;
    lastAutoEntry.current = entry;
    update({ entry });
  }, [update]);
  const contract = state.size.data;
  const activePicked = picked && picked.contractId === draft.conid ? picked : undefined;
  const isSpread = draft.instrument === "option_spread";
  const label = draft.spread?.underlying_symbol ?? activePicked?.symbol ?? contract?.symbol ?? "Option";
  useVisibleControls("optionPremium", "riskBudget");
  const draftReview = useWorkspaceReview({
    label: `${label} · local-only draft feedback`,
    automatic: 20,
    evidenceKey: JSON.stringify(draft),
    findings: optionDraftFindings(draft, sizingCurrent ? contract?.sizing : undefined),
  });

  return <form id={draftReview.id} tabIndex={-1} className="foundation-card option-editor" data-agent-hidden="" aria-label="Option plan"
    onSubmit={(event) => { event.preventDefault(); if (sizingCurrent && !save.isPending) save.mutate(); }}>
    <header className="option-editor-heading">
      <div className="option-editor-title">
        <span className="plan-type-icon option"><GitFork aria-hidden="true" size={18} /></span>
        <div>
          <h2>{plan ? (isSpread ? "Edit vertical spread plan" : "Edit option plan") : "Plan an option"}</h2>
          <p data-review-field="option_anchor" tabIndex={-1}>{isSpread ? "Defined-risk vertical debit spread, sized strictly to your dollar risk budget."
            : "Long single-leg call or put, sized strictly to your dollar risk budget."}</p>
        </div>
      </div>
      <div className="option-editor-head-actions">
        {draftReview.open && <Button type="button" onClick={draftReview.open}>
          <MessageSquare size={14} aria-hidden="true" /> Review draft
        </Button>}
        <Button type="button" disabled={save.isPending} onClick={close}>Close editor</Button>
      </div>
    </header>
    {draft.conid > 0 && <div className="option-editor-badges">
      <CatalystBadge conid={draft.conid} symbol={draft.spread?.underlying_symbol ?? activePicked?.symbol ?? contract?.symbol ?? undefined} />
      <PlanCorrelationWarning conid={draft.conid} />
    </div>}
    <fieldset disabled={save.isPending} className="option-editor-grid">
      <OptionContractSection plan={plan} conid={draft.conid} contract={contract} select={select}
        onFillPremium={fillPremium} onPickedChange={setPicked} />
      <section className="option-editor-section option-right-column">
        <div className="option-right-body">
          <h3>Premium and risk</h3>
          <div className="option-premium-fields">
            <label>Option premium limit ($)<input data-review-field="entry" aria-label="Option premium limit" inputMode="decimal" placeholder="e.g. 4.20"
              value={draft.entry} onChange={(event) => { lastAutoEntry.current = null; update({ entry: event.target.value }); }} /></label>
            <label>Risk budget ($)<input data-review-field="risk_budget" aria-label="Risk budget" inputMode="decimal" placeholder="500" value={draft.risk_budget}
              onChange={(event) => update({ risk_budget: event.target.value })} /></label>
          </div>
          <OptionEstimate state={state} />
          <OptionPlanSettings state={state} />
        </div>
        <footer className="option-editor-footer">
          {save.error ? <p role="alert">{planError(save.error)}</p>
            : <span className="option-footer-note">Saved locally · Sends no broker orders</span>}
          <Button type="submit" className="plans-new" disabled={!sizingCurrent || save.isPending}>
            {save.isPending ? "Saving…" : plan ? "Save changes" : "Save draft"}
          </Button>
        </footer>
      </section>
    </fieldset>
  </form>;
}

function OptionEstimate({ state }: { state: State }) {
  const { draft, size, sizingCurrent } = state;
  const sizing = sizingCurrent ? size.data?.sizing : undefined;
  const unitCost = draft.entry && Number.isFinite(Number(draft.entry)) && Number(draft.entry) > 0 ? Number(draft.entry) * 100 : null;
  if (sizing) {
    return <div className="option-sizing-card" data-zero={sizing.quantity === 0 || undefined} role="status">
      <div className="option-sizing-headline">
        <strong>{sizing.quantity} {sizing.quantity === 1 ? "contract" : "contracts"} · ${sizing.planned_risk} at risk</strong>
        <span>Full premium at risk. Close manually.</span>
      </div>
      <dl className="option-sizing-metrics">
        <div><dt>Planned risk</dt><dd>{formatUsd(sizing.planned_risk)}</dd></div>
        <div><dt>Cost / contract</dt><dd>{unitCost != null ? formatUsd(unitCost) : "—"}</dd></div>
        <div><dt>Budget left</dt><dd>{formatUsd(Math.max(0, Number(draft.risk_budget || 0) - Number(sizing.planned_risk || 0)))}</dd></div>
      </dl>
    </div>;
  }
  return <div className="option-sizing-card option-sizing-empty" role="status">
    {size.error ? <span role="alert">{planError(size.error)}</span>
      : <span>{draft.conid && draft.entry ? "Calculating size…" : "Select a contract and enter your premium to calculate size."}</span>}
    <small>Full premium at risk. Manual exit only.</small>
  </div>;
}

function OptionPlanSettings({ state: { draft, update } }: { state: State }) {
  return <div className="option-plan-settings">
    <h4>Plan settings</h4>
    <div className="option-premium-fields">
      <Picker label="Trade horizon" value={draft.horizon} onChange={(horizon) => update({ horizon })}
        groups={[{ items: [{ value: "swing", label: "Swing" }, { value: "intraday", label: "Intraday" }] }]} />
      <Picker label="Playbook" value={draft.playbook ?? ""} onChange={(value) => update({ playbook: value || null })}
        groups={[{ items: [{ value: "", label: "No playbook" }, ...Object.entries(playbookNames).map(([value, label]) => ({ value: value as PlaybookId, label }))] }]} />
    </div>
    <OptionEntryExpiry value={draft.entry_expires_at} onChange={(entry_expires_at) => update({ entry_expires_at })} />
    <label className="option-watch">
      <input type="checkbox" checked={draft.watching} onChange={(event) => update({ watching: event.target.checked })} />
      <span>Watch plan live while Plans is open</span>
    </label>
  </div>;
}

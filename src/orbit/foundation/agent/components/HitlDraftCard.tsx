import { type MouseEvent, useState } from "react";
import { Link } from "react-router-dom";
import type { BentoTone } from "@/types/agentDock";
import type {
  DraftHorizon,
  HitlDraftCard as HitlDraftCardType,
  HitlResolutionInput,
} from "@/types/agentInlineCards";
import { type DraftFormValues, validateDraftEdits } from "../domain/hitlCardValidation";

interface HitlDraftCardProps {
  card: HitlDraftCardType;
  onResolveHitl?: (input: HitlResolutionInput) => void;
}

function resolveDraftBadge(card: HitlDraftCardType): { label: string; tone: BentoTone } {
  if (card.state === "pending_confirm") return { label: "Confirm required", tone: "warn" };
  if (card.state === "submitting") return { label: "Saving…", tone: "neutral" };
  if (card.state === "confirmed") return { label: "Draft saved", tone: "up" };
  if (card.state === "cancelled") return { label: "Cancelled", tone: "neutral" };
  return { label: "Unavailable", tone: "down" };
}

function formatDollar(value?: string | null): string | null {
  if (!value) return null;
  return value.startsWith("$") ? value : `$${value}`;
}

function DraftSizingStrip({ card }: { card: HitlDraftCardType }) {
  const items: Array<{ label: string; value: string }> = [];
  if (card.quantity != null) items.push({ label: "Quantity", value: String(card.quantity) });
  const planned = formatDollar(card.planned_risk);
  if (planned) items.push({ label: "Planned risk", value: planned });
  const maxRisk = formatDollar(card.max_risk);
  if (maxRisk) items.push({ label: "Max risk", value: maxRisk });
  if (card.playbook) items.push({ label: "Playbook", value: card.playbook });
  if (items.length === 0) return null;
  return (
    <dl className="agent-hitl-sizing" aria-label="Draft sizing summary">
      {items.map((item) => (
        <div key={item.label} className="agent-hitl-sizing-item">
          <dt>{item.label}</dt>
          <dd>{item.value}</dd>
        </div>
      ))}
    </dl>
  );
}

interface DraftFormFieldsProps {
  values: DraftFormValues;
  disabled: boolean;
  onChange: (next: Partial<DraftFormValues>) => void;
}

function DraftFormFields({ values, disabled, onChange }: DraftFormFieldsProps) {
  return (
    <div className="agent-hitl-form">
      <label className="agent-hitl-field">
        <span>Horizon</span>
        <select aria-label="Draft horizon" value={values.horizon} disabled={disabled} onChange={(e) => onChange({ horizon: e.target.value as DraftHorizon })}>
          <option value="intraday">Intraday</option>
          <option value="swing">Swing</option>
        </select>
      </label>
      <label className="agent-hitl-field">
        <span>Risk budget ($)</span>
        <input type="number" step="0.01" aria-label="Risk budget ($)" value={values.riskBudget} disabled={disabled} onChange={(e) => onChange({ riskBudget: e.target.value })} />
      </label>
      <label className="agent-hitl-field">
        <span>Entry ($)</span>
        <input type="number" step="0.01" aria-label="Entry price ($)" value={values.entry} disabled={disabled} onChange={(e) => onChange({ entry: e.target.value })} />
      </label>
      <label className="agent-hitl-field">
        <span>Stop ($)</span>
        <input type="number" step="0.01" aria-label="Stop price ($)" value={values.stop} disabled={disabled} onChange={(e) => onChange({ stop: e.target.value })} />
      </label>
      <label className="agent-hitl-field">
        <span>Trigger ($)</span>
        <input type="number" step="0.01" aria-label="Trigger price ($)" value={values.trigger} disabled={disabled} onChange={(e) => onChange({ trigger: e.target.value })} />
      </label>
      <label className="agent-hitl-field">
        <span>Targets ($)</span>
        <input type="text" aria-label="Targets ($)" value={values.targetsText} disabled={disabled} onChange={(e) => onChange({ targetsText: e.target.value })} />
      </label>
    </div>
  );
}

interface DraftCardActionsProps {
  enabled: boolean;
  onConfirm: (event: MouseEvent<HTMLButtonElement>) => void;
  onCancel: (event: MouseEvent<HTMLButtonElement>) => void;
}

function DraftCardActions({ enabled, onConfirm, onCancel }: DraftCardActionsProps) {
  return (
    <footer className="agent-hitl-actions">
      <button type="button" className="agent-hitl-confirm" disabled={!enabled} onClick={onConfirm}>
        Save local draft
      </button>
      <button type="button" className="agent-hitl-cancel" disabled={!enabled} onClick={onCancel}>
        Cancel
      </button>
    </footer>
  );
}

function DraftReadOnlySummary({ card }: { card: HitlDraftCardType }) {
  if (card.state === "cancelled") {
    return <p className="agent-inline-card-empty">Draft cancelled — nothing was saved.</p>;
  }
  if (card.state === "unavailable") {
    return <p className="agent-inline-card-empty">{card.error_message ?? "Plan draft unavailable."}</p>;
  }
  const entry = formatDollar(card.entry) ?? "—";
  const stop = formatDollar(card.stop) ?? "—";
  const risk = formatDollar(card.planned_risk ?? card.risk_budget) ?? "—";
  return (
    <>
      <div className="agent-hitl-sizing" aria-label="Saved draft summary">
        <span>Entry {entry}</span>
        <span>Stop {stop}</span>
        <span>Risk {risk}</span>
        {card.quantity != null && <span>Qty {card.quantity}</span>}
      </div>
      <footer className="agent-inline-card-foot">
        <Link to="/plans" className="agent-inline-card-link">Open Plans</Link>
      </footer>
    </>
  );
}

function DraftEditableBody({ card, onResolveHitl }: HitlDraftCardProps) {
  const [values, setValues] = useState<DraftFormValues>({
    horizon: card.horizon,
    riskBudget: card.risk_budget ?? "",
    trigger: card.trigger ?? "",
    entry: card.entry ?? "",
    stop: card.stop ?? "",
    targetsText: card.targets.join(", "),
  });
  const [validationError, setValidationError] = useState<string | null>(null);
  const canAct = card.state === "pending_confirm" && Boolean(card.interrupt_id) && Boolean(onResolveHitl);
  const displayError = validationError ?? card.error_message ?? null;

  const handleConfirm = (event: MouseEvent<HTMLButtonElement>) => {
    if (!event.nativeEvent.isTrusted || !canAct || !card.interrupt_id || !onResolveHitl) return;
    const result = validateDraftEdits(values, card.max_risk);
    if (!result.ok) return setValidationError(result.error);
    setValidationError(null);
    onResolveHitl({ cardId: card.id, thread_id: card.thread_id, interrupt_id: card.interrupt_id, decision: "confirm", draft_edits: result.edits });
  };

  const handleCancel = (event: MouseEvent<HTMLButtonElement>) => {
    if (!event.nativeEvent.isTrusted || !canAct || !card.interrupt_id || !onResolveHitl) return;
    setValidationError(null);
    onResolveHitl({ cardId: card.id, thread_id: card.thread_id, interrupt_id: card.interrupt_id, decision: "cancel" });
  };

  return (
    <>
      <DraftFormFields values={values} disabled={card.state === "submitting"} onChange={(next) => { setValidationError(null); setValues((prev) => ({ ...prev, ...next })); }} />
      {displayError && <p className="agent-hitl-error" role="alert">{displayError}</p>}
      <p className="agent-hitl-safety">Saves a local draft only — nothing is sent to IBKR.</p>
      <DraftCardActions enabled={canAct} onConfirm={handleConfirm} onCancel={handleCancel} />
    </>
  );
}

export function HitlDraftCard({ card, onResolveHitl }: HitlDraftCardProps) {
  const badge = resolveDraftBadge(card);
  const isEditable = card.state === "pending_confirm" || card.state === "submitting";
  return (
    <article className="agent-inline-card agent-hitl-card" data-kind="hitl_draft" data-state={card.state} aria-label={`${card.symbol} plan draft confirmation`}>
      <header className="agent-inline-card-head">
        <div className="agent-inline-card-title">
          <strong className="agent-inline-card-symbol">{card.symbol}</strong>
          <span className="agent-inline-card-kind">Plan draft</span>
        </div>
        <span className="agent-inline-badge" data-tone={badge.tone}>{badge.label}</span>
      </header>
      <DraftSizingStrip card={card} />
      {isEditable ? <DraftEditableBody card={card} onResolveHitl={onResolveHitl} /> : <DraftReadOnlySummary card={card} />}
    </article>
  );
}

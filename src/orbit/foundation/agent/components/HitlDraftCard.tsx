import { type FormEvent, type MouseEvent, useId, useRef, useState } from "react";
import { Link } from "react-router-dom";
import type { BentoTone } from "@/types/agentDock";
import type {
  DraftHorizon,
  HitlDraftCard as HitlDraftCardType,
  HitlResolutionInput,
} from "@/types/agentInlineCards";
import { type DraftFormValues, validateDraftEdits } from "../domain/hitlCardValidation";
import { useCardSettleFocus } from "../useCardSettleFocus";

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

function DraftSizingStrip({ card, editable }: { card: HitlDraftCardType; editable: boolean }) {
  const items: Array<{ label: string; value: string }> = [];
  if (card.quantity != null) items.push({ label: "Quantity", value: String(card.quantity) });
  const planned = formatDollar(card.planned_risk);
  if (planned) items.push({ label: "Planned risk", value: planned });
  const maxRisk = formatDollar(card.max_risk);
  if (maxRisk) items.push({ label: "Max risk", value: maxRisk });
  if (card.playbook) items.push({ label: "Playbook", value: card.playbook });
  if (items.length === 0) return null;
  return (
    <div className="agent-hitl-sizing-wrap">
      {editable && <span className="agent-hitl-sizing-note">Proposed — recalculated on save</span>}
      <dl className="agent-hitl-sizing" aria-label="Draft sizing summary">
        {items.map((item) => (
          <div key={item.label} className="agent-hitl-sizing-item"><dt>{item.label}</dt><dd>{item.value}</dd></div>
        ))}
      </dl>
    </div>
  );
}

interface DraftFormFieldsProps {
  values: DraftFormValues;
  disabled: boolean;
  errorId?: string;
  onChange: (next: Partial<DraftFormValues>) => void;
}

function DraftFormFields({ values, disabled, errorId, onChange }: DraftFormFieldsProps) {
  const invalid = Boolean(errorId);
  return (
    <div className="agent-hitl-form">
      <label className="agent-hitl-field">
        <span>Horizon</span>
        <select value={values.horizon} disabled={disabled} aria-invalid={invalid || undefined} aria-describedby={errorId}
          onChange={(e) => onChange({ horizon: e.target.value as DraftHorizon })}>
          <option value="intraday">Intraday</option>
          <option value="swing">Swing</option>
        </select>
      </label>
      <label className="agent-hitl-field">
        <span>Risk budget ($)</span>
        <input type="text" inputMode="decimal" value={values.riskBudget} disabled={disabled} aria-invalid={invalid || undefined} aria-describedby={errorId}
          onChange={(e) => onChange({ riskBudget: e.target.value })} />
      </label>
      <label className="agent-hitl-field">
        <span>Entry ($)</span>
        <input type="text" inputMode="decimal" value={values.entry} disabled={disabled} aria-invalid={invalid || undefined} aria-describedby={errorId}
          onChange={(e) => onChange({ entry: e.target.value })} />
      </label>
      <label className="agent-hitl-field">
        <span>Stop ($)</span>
        <input type="text" inputMode="decimal" value={values.stop} disabled={disabled} aria-invalid={invalid || undefined} aria-describedby={errorId}
          onChange={(e) => onChange({ stop: e.target.value })} />
      </label>
      <label className="agent-hitl-field">
        <span>Trigger ($ optional)</span>
        <input type="text" inputMode="decimal" value={values.trigger} disabled={disabled} aria-invalid={invalid || undefined} aria-describedby={errorId}
          onChange={(e) => onChange({ trigger: e.target.value })} />
      </label>
      <label className="agent-hitl-field agent-hitl-field-wide">
        <span>Targets ($)</span>
        <input type="text" value={values.targetsText} disabled={disabled} aria-invalid={invalid || undefined} aria-describedby={errorId}
          onChange={(e) => onChange({ targetsText: e.target.value })} />
      </label>
    </div>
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
  return (
    <>
      <dl className="agent-hitl-sizing" aria-label="Saved draft levels">
        <div className="agent-hitl-sizing-item"><dt>Entry</dt><dd>{entry}</dd></div>
        <div className="agent-hitl-sizing-item"><dt>Stop</dt><dd>{stop}</dd></div>
        <div className="agent-hitl-sizing-item"><dt>Horizon</dt><dd>{card.horizon}</dd></div>
      </dl>
      <p className="agent-hitl-safety">Local draft only — nothing was sent to IBKR.</p>
      <footer className="agent-inline-card-foot">
        <Link to="/plans" className="agent-inline-card-link">Open Plans</Link>
      </footer>
    </>
  );
}

function DraftEditableBody({ card, onResolveHitl }: HitlDraftCardProps) {
  const errorId = useId();
  const [values, setValues] = useState<DraftFormValues>({
    horizon: card.horizon,
    riskBudget: card.risk_budget ?? "",
    trigger: card.trigger ?? "",
    entry: card.entry ?? "",
    stop: card.stop ?? "",
    targetsText: card.targets.join(", "),
  });
  const [validationError, setValidationError] = useState<string | null>(null);
  const [dismissedServerErr, setDismissedServerErr] = useState<string | null>(null);
  const canAct = card.state === "pending_confirm" && Boolean(card.interrupt_id) && Boolean(onResolveHitl);
  const serverErrKey = card.error_message ? `${card.interrupt_id ?? ""}:${card.error_message}` : null;
  const serverError = serverErrKey && serverErrKey !== dismissedServerErr ? card.error_message ?? null : null;
  const displayError = validationError ?? serverError;

  const updateFields = (next: Partial<DraftFormValues>) => {
    setValidationError(null);
    if (serverErrKey) setDismissedServerErr(serverErrKey);
    setValues((prev) => ({ ...prev, ...next }));
  };

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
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
    <form className="agent-hitl-form-wrap" onSubmit={handleSubmit}>
      <DraftFormFields values={values} disabled={card.state === "submitting"} errorId={displayError ? errorId : undefined} onChange={updateFields} />
      {displayError && <p id={errorId} className="agent-hitl-error" role={validationError ? "alert" : undefined}>{displayError}</p>}
      <p className="agent-hitl-safety">Saves a local draft only — nothing is sent to IBKR.</p>
      <footer className="agent-hitl-actions">
        <button type="submit" className="agent-hitl-confirm" disabled={!canAct}>Save local draft</button>
        <button type="button" className="agent-hitl-cancel" disabled={!canAct} onClick={handleCancel}>Cancel</button>
      </footer>
    </form>
  );
}

export function HitlDraftCard({ card, onResolveHitl }: HitlDraftCardProps) {
  const cardRef = useRef<HTMLElement>(null);
  useCardSettleFocus(cardRef, card.state);
  const badge = resolveDraftBadge(card);
  const isEditable = card.state === "pending_confirm" || card.state === "submitting";
  const showSizing = isEditable || card.state === "confirmed";
  return (
    <article ref={cardRef} tabIndex={-1} className="agent-inline-card agent-hitl-card" data-kind="hitl_draft" data-state={card.state} aria-label={`${card.symbol} plan draft confirmation`}>
      <header className="agent-inline-card-head">
        <div className="agent-inline-card-title">
          <strong className="agent-inline-card-symbol">{card.symbol}</strong>
          <span className="agent-inline-card-kind">Plan draft</span>
        </div>
        <span className="agent-inline-badge" data-tone={badge.tone}>{badge.label}</span>
      </header>
      {showSizing && <DraftSizingStrip card={card} editable={isEditable} />}
      {isEditable ? <DraftEditableBody card={card} onResolveHitl={onResolveHitl} /> : <DraftReadOnlySummary card={card} />}
    </article>
  );
}

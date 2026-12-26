import { type FormEvent, type MouseEvent, useId, useRef, useState } from "react";
import type { BentoTone } from "@/types/agentDock";
import type {
  AlertDirection,
  HitlAlertCard as HitlAlertCardType,
  HitlResolutionInput,
} from "@/types/agentInlineCards";
import { type AlertFormValues, validateAlertEdits } from "../domain/hitlCardValidation";
import { useCardSettleFocus } from "../useCardSettleFocus";

interface HitlAlertCardProps {
  card: HitlAlertCardType;
  onResolveHitl?: (input: HitlResolutionInput) => void;
}

function resolveAlertBadge(card: HitlAlertCardType): { label: string; tone: BentoTone } {
  if (card.state === "pending_confirm") return { label: "Confirm required", tone: "warn" };
  if (card.state === "submitting") return { label: "Saving…", tone: "neutral" };
  if (card.state === "confirmed") {
    return { label: card.saved_rule_id != null ? `Alert #${card.saved_rule_id} saved` : "Saved", tone: "up" };
  }
  if (card.state === "cancelled") return { label: "Cancelled", tone: "neutral" };
  return { label: "Unavailable", tone: "down" };
}

function formatDirection(direction: AlertDirection): string {
  return direction === "crosses_above" ? "Crosses above" : "Crosses below";
}

interface AlertFormFieldsProps {
  values: AlertFormValues;
  disabled: boolean;
  errorId?: string;
  onChange: (next: Partial<AlertFormValues>) => void;
}

function AlertFormFields({ values, disabled, errorId, onChange }: AlertFormFieldsProps) {
  const invalid = Boolean(errorId);
  return (
    <div className="agent-hitl-form">
      <label className="agent-hitl-field">
        <span>Direction</span>
        <select value={values.direction} disabled={disabled} aria-invalid={invalid || undefined} aria-describedby={errorId}
          onChange={(e) => onChange({ direction: e.target.value as AlertDirection })}>
          <option value="crosses_above">Crosses above</option>
          <option value="crosses_below">Crosses below</option>
        </select>
      </label>
      <label className="agent-hitl-field">
        <span>Price ($)</span>
        <input type="text" inputMode="decimal" value={values.price} disabled={disabled} aria-invalid={invalid || undefined} aria-describedby={errorId}
          onChange={(e) => onChange({ price: e.target.value })} />
      </label>
      <label className="agent-hitl-field agent-hitl-field-wide">
        <span>Name</span>
        <input type="text" maxLength={120} value={values.name} disabled={disabled} aria-invalid={invalid || undefined} aria-describedby={errorId}
          onChange={(e) => onChange({ name: e.target.value })} />
      </label>
    </div>
  );
}

function AlertReadOnlySummary({ card }: { card: HitlAlertCardType }) {
  if (card.state === "cancelled") {
    return <p className="agent-inline-card-empty">Alert cancelled — nothing was saved.</p>;
  }
  if (card.state === "unavailable") {
    return <p className="agent-inline-card-empty">{card.error_message ?? "Price alert unavailable."}</p>;
  }
  const priceLabel = card.price != null ? `$${card.price.toFixed(2)}` : "—";
  return (
    <>
      <dl className="agent-hitl-sizing" aria-label="Saved alert summary">
        <div className="agent-hitl-sizing-item"><dt>Trigger</dt><dd>{formatDirection(card.direction)} {priceLabel}</dd></div>
        <div className="agent-hitl-sizing-item"><dt>Name</dt><dd>{card.name}</dd></div>
      </dl>
      <p className="agent-hitl-safety">Local Orbit alert only — no broker order.</p>
    </>
  );
}

function AlertEditableBody({ card, onResolveHitl }: HitlAlertCardProps) {
  const errorId = useId();
  const [values, setValues] = useState<AlertFormValues>({
    name: card.name,
    price: card.price != null ? String(card.price) : "",
    direction: card.direction,
  });
  const [validationError, setValidationError] = useState<string | null>(null);
  const [dismissedServerErr, setDismissedServerErr] = useState<string | null>(null);
  const canAct = card.state === "pending_confirm" && Boolean(card.interrupt_id) && Boolean(onResolveHitl);
  const serverErrKey = card.error_message ? `${card.interrupt_id ?? ""}:${card.error_message}` : null;
  const serverError = serverErrKey && serverErrKey !== dismissedServerErr ? card.error_message ?? null : null;
  const displayError = validationError ?? serverError;

  const updateFields = (next: Partial<AlertFormValues>) => {
    setValidationError(null);
    if (serverErrKey) setDismissedServerErr(serverErrKey);
    setValues((prev) => ({ ...prev, ...next }));
  };

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!event.nativeEvent.isTrusted || !canAct || !card.interrupt_id || !onResolveHitl) return;
    const result = validateAlertEdits(values);
    if (!result.ok) return setValidationError(result.error);
    setValidationError(null);
    onResolveHitl({ cardId: card.id, thread_id: card.thread_id, interrupt_id: card.interrupt_id, decision: "confirm", alert_edits: result.edits });
  };

  const handleCancel = (event: MouseEvent<HTMLButtonElement>) => {
    if (!event.nativeEvent.isTrusted || !canAct || !card.interrupt_id || !onResolveHitl) return;
    setValidationError(null);
    onResolveHitl({ cardId: card.id, thread_id: card.thread_id, interrupt_id: card.interrupt_id, decision: "cancel" });
  };

  return (
    <form className="agent-hitl-form-wrap" onSubmit={handleSubmit}>
      <AlertFormFields values={values} disabled={card.state === "submitting"} errorId={displayError ? errorId : undefined} onChange={updateFields} />
      {displayError && <p id={errorId} className="agent-hitl-error" role={validationError ? "alert" : undefined}>{displayError}</p>}
      <p className="agent-hitl-safety">Creates a local Orbit alert only — no broker order.</p>
      <footer className="agent-hitl-actions">
        <button type="submit" className="agent-hitl-confirm" disabled={!canAct}>Create local alert</button>
        <button type="button" className="agent-hitl-cancel" disabled={!canAct} onClick={handleCancel}>Cancel</button>
      </footer>
    </form>
  );
}

export function HitlAlertCard({ card, onResolveHitl }: HitlAlertCardProps) {
  const cardRef = useRef<HTMLElement>(null);
  useCardSettleFocus(cardRef, card.state);
  const badge = resolveAlertBadge(card);
  const isEditable = card.state === "pending_confirm" || card.state === "submitting";
  return (
    <article ref={cardRef} tabIndex={-1} className="agent-inline-card agent-hitl-card" data-kind="hitl_alert" data-state={card.state} aria-label={`${card.symbol} price alert confirmation`}>
      <header className="agent-inline-card-head">
        <div className="agent-inline-card-title">
          <strong className="agent-inline-card-symbol">{card.symbol}</strong>
          <span className="agent-inline-card-kind">Price alert</span>
        </div>
        <span className="agent-inline-badge" data-tone={badge.tone}>{badge.label}</span>
      </header>
      {isEditable ? <AlertEditableBody card={card} onResolveHitl={onResolveHitl} /> : <AlertReadOnlySummary card={card} />}
    </article>
  );
}

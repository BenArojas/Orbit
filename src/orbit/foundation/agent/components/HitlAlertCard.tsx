import { type MouseEvent, useState } from "react";
import type { BentoTone } from "@/types/agentDock";
import type {
  AlertDirection,
  HitlAlertCard as HitlAlertCardType,
  HitlResolutionInput,
} from "@/types/agentInlineCards";
import { type AlertFormValues, validateAlertEdits } from "../domain/hitlCardValidation";

interface HitlAlertCardProps {
  card: HitlAlertCardType;
  onResolveHitl?: (input: HitlResolutionInput) => void;
}

function resolveAlertBadge(card: HitlAlertCardType): { label: string; tone: BentoTone } {
  if (card.state === "pending_confirm") return { label: "Confirm required", tone: "warn" };
  if (card.state === "submitting") return { label: "Saving…", tone: "neutral" };
  if (card.state === "confirmed") {
    return {
      label: card.saved_rule_id != null ? `Alert #${card.saved_rule_id} saved` : "Saved",
      tone: "up",
    };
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
  onChange: (next: Partial<AlertFormValues>) => void;
}

function AlertFormFields({ values, disabled, onChange }: AlertFormFieldsProps) {
  return (
    <div className="agent-hitl-form">
      <label className="agent-hitl-field">
        <span>Direction</span>
        <select
          aria-label="Alert direction"
          value={values.direction}
          disabled={disabled}
          onChange={(e) => onChange({ direction: e.target.value as AlertDirection })}
        >
          <option value="crosses_above">Crosses above</option>
          <option value="crosses_below">Crosses below</option>
        </select>
      </label>
      <label className="agent-hitl-field">
        <span>Price ($)</span>
        <input
          type="number"
          step="0.01"
          aria-label="Alert price"
          value={values.price}
          disabled={disabled}
          onChange={(e) => onChange({ price: e.target.value })}
        />
      </label>
      <label className="agent-hitl-field agent-hitl-field-wide">
        <span>Name</span>
        <input
          type="text"
          maxLength={120}
          aria-label="Alert name"
          value={values.name}
          disabled={disabled}
          onChange={(e) => onChange({ name: e.target.value })}
        />
      </label>
    </div>
  );
}

interface AlertCardActionsProps {
  enabled: boolean;
  onConfirm: (event: MouseEvent<HTMLButtonElement>) => void;
  onCancel: (event: MouseEvent<HTMLButtonElement>) => void;
}

function AlertCardActions({ enabled, onConfirm, onCancel }: AlertCardActionsProps) {
  return (
    <footer className="agent-hitl-actions">
      <button type="button" className="agent-hitl-confirm" disabled={!enabled} onClick={onConfirm}>
        Create local alert
      </button>
      <button type="button" className="agent-hitl-cancel" disabled={!enabled} onClick={onCancel}>
        Cancel
      </button>
    </footer>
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
    <div className="agent-hitl-sizing" aria-label="Saved alert summary">
      <span>{formatDirection(card.direction)} {priceLabel}</span>
      <span>{card.name}</span>
    </div>
  );
}

function AlertEditableBody({ card, onResolveHitl }: HitlAlertCardProps) {
  const [values, setValues] = useState<AlertFormValues>({
    name: card.name,
    price: card.price != null ? String(card.price) : "",
    direction: card.direction,
  });
  const [validationError, setValidationError] = useState<string | null>(null);
  const canAct = card.state === "pending_confirm" && Boolean(card.interrupt_id) && Boolean(onResolveHitl);
  const displayError = validationError ?? card.error_message ?? null;

  const handleConfirm = (event: MouseEvent<HTMLButtonElement>) => {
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
    <>
      <AlertFormFields values={values} disabled={card.state === "submitting"} onChange={(next) => { setValidationError(null); setValues((prev) => ({ ...prev, ...next })); }} />
      {displayError && <p className="agent-hitl-error" role="alert">{displayError}</p>}
      <p className="agent-hitl-safety">Creates a local Orbit alert only — no broker order.</p>
      <AlertCardActions enabled={canAct} onConfirm={handleConfirm} onCancel={handleCancel} />
    </>
  );
}

export function HitlAlertCard({ card, onResolveHitl }: HitlAlertCardProps) {
  const badge = resolveAlertBadge(card);
  const isEditable = card.state === "pending_confirm" || card.state === "submitting";
  return (
    <article className="agent-inline-card agent-hitl-card" data-kind="hitl_alert" data-state={card.state} aria-label={`${card.symbol} price alert confirmation`}>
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

import { type FormEvent, type MouseEvent, useId, useRef, useState } from "react";
import { Link } from "react-router-dom";
import type { BentoTone } from "@/types/agentDock";
import type {
  DraftHorizon,
  HitlResolutionInput,
  ThesisAlternativeName,
  ThesisAlternativeSummary,
  ThesisBuilderCard as ThesisBuilderCardType,
  ThesisBuilderState,
  ThesisMarketSummary,
} from "@/types/agentInlineCards";
import {
  defaultSelectedAlternatives,
  formatAlternativeHeadline,
  type ThesisInputFormValues,
  validateSelectedAlternatives,
  validateThesisInputs,
} from "../domain/thesisCardValidation";
import { useCardSettleFocus } from "../useCardSettleFocus";

interface ThesisBuilderCardProps {
  card: ThesisBuilderCardType;
  onResolveHitl?: (input: HitlResolutionInput) => void;
}

function resolveThesisBadge(card: ThesisBuilderCardType): { label: string; tone: BentoTone } {
  if (card.state === "needs_input") return { label: "Details needed", tone: "warn" };
  if (card.state === "select_alternatives") return { label: "Choose drafts", tone: "warn" };
  if (card.state === "submitting") return { label: "Working…", tone: "neutral" };
  if (card.state === "confirmed") {
    const count = card.saved_names.length;
    return { label: count > 0 ? `Saved ${count} draft${count === 1 ? "" : "s"}` : "Drafts saved", tone: "up" };
  }
  if (card.state === "cancelled") return { label: "Cancelled", tone: "neutral" };
  return { label: "Unavailable", tone: "down" };
}

function formatMarketDollar(value?: string | null): string | null {
  if (!value) return null;
  return value.startsWith("$") ? value : `$${value}`;
}

function sendThesisResolution(
  isTrusted: boolean,
  card: ThesisBuilderCardType,
  canAct: boolean,
  onResolveHitl: ThesisBuilderCardProps["onResolveHitl"],
  payload: Pick<HitlResolutionInput, "decision" | "fallback_state" | "thesis_edits">,
): void {
  if (!isTrusted || !canAct || !card.interrupt_id || !onResolveHitl) return;
  onResolveHitl({
    cardId: card.id,
    thread_id: card.thread_id,
    interrupt_id: card.interrupt_id,
    graph_kind: "thesis",
    ...payload,
  });
}

function ThesisHintsBlock({ card }: { card: ThesisBuilderCardType }) {
  if (!card.entry_idea && !card.invalidation_idea && card.warnings.length === 0) return null;
  return (
    <div className="agent-thesis-hints">
      {card.entry_idea && <p><strong>Entry idea:</strong> {card.entry_idea}</p>}
      {card.invalidation_idea && <p><strong>Invalidation:</strong> {card.invalidation_idea}</p>}
      {card.warnings.map((warning, idx) => (
        <p key={`${idx}-${warning}`} className="agent-thesis-warning">{warning}</p>
      ))}
    </div>
  );
}

function ThesisMarketBar({ market }: { market?: ThesisMarketSummary | null }) {
  if (!market) return null;
  const quote =
    market.entry_data_eligible && market.bid != null && market.ask != null
      ? `$${market.bid.toFixed(2)} / $${market.ask.toFixed(2)}`
      : "Fresh quote unavailable";
  const typicalMove = formatMarketDollar(market.typical_move);
  const maxRisk = formatMarketDollar(market.max_risk);
  return (
    <dl className="agent-hitl-sizing agent-thesis-market" aria-label="Verified market summary">
      <div className="agent-hitl-sizing-item"><dt>IBKR bid / ask</dt><dd>{quote}</dd></div>
      {typicalMove && <div className="agent-hitl-sizing-item"><dt>Typical move</dt><dd>{typicalMove}</dd></div>}
      {maxRisk && <div className="agent-hitl-sizing-item"><dt>Max risk</dt><dd>{maxRisk}</dd></div>}
    </dl>
  );
}

interface ThesisInputFieldsProps {
  values: ThesisInputFormValues;
  disabled: boolean;
  errorId?: string;
  onChange: (next: Partial<ThesisInputFormValues>) => void;
}

function ThesisInputFields({ values, disabled, errorId, onChange }: ThesisInputFieldsProps) {
  const invalid = Boolean(errorId);
  return (
    <div className="agent-hitl-form">
      <label className="agent-hitl-field">
        <span>Ticker</span>
        <input type="text" maxLength={10} value={values.symbol} disabled={disabled} aria-invalid={invalid || undefined} aria-describedby={errorId}
          onChange={(e) => onChange({ symbol: e.target.value.toUpperCase() })} />
      </label>
      <label className="agent-hitl-field">
        <span>Hold length</span>
        <select value={values.horizon} disabled={disabled} aria-invalid={invalid || undefined} aria-describedby={errorId}
          onChange={(e) => onChange({ horizon: e.target.value as DraftHorizon })}>
          <option value="intraday">Intraday</option>
          <option value="swing">Swing</option>
        </select>
      </label>
      <label className="agent-hitl-field agent-hitl-field-wide">
        <span>Risk budget ($)</span>
        <input type="text" inputMode="decimal" value={values.riskBudget} disabled={disabled} aria-invalid={invalid || undefined} aria-describedby={errorId}
          onChange={(e) => onChange({ riskBudget: e.target.value })} />
      </label>
    </div>
  );
}

function ThesisInputsStage({ card, onResolveHitl }: ThesisBuilderCardProps) {
  const errorId = useId();
  const [values, setValues] = useState<ThesisInputFormValues>({
    symbol: card.symbol ?? "",
    horizon: card.horizon ?? "swing",
    riskBudget: card.risk_budget ?? "",
  });
  const [validationError, setValidationError] = useState<string | null>(null);
  const [dismissedServerErr, setDismissedServerErr] = useState<string | null>(null);
  const canAct = card.state === "needs_input" && Boolean(card.interrupt_id) && Boolean(onResolveHitl);
  const serverErrKey = card.error_message ? `${card.interrupt_id ?? ""}:${card.error_message}` : null;
  const serverError = serverErrKey && serverErrKey !== dismissedServerErr ? card.error_message ?? null : null;
  const displayError = validationError ?? serverError;

  const updateFields = (next: Partial<ThesisInputFormValues>) => {
    setValidationError(null);
    if (serverErrKey) setDismissedServerErr(serverErrKey);
    setValues((prev) => ({ ...prev, ...next }));
  };

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!event.nativeEvent.isTrusted || !canAct) return;
    const result = validateThesisInputs(values, card.market?.max_risk);
    if (!result.ok) return setValidationError(result.error);
    setValidationError(null);
    sendThesisResolution(true, card, canAct, onResolveHitl, {
      decision: "confirm",
      fallback_state: "needs_input",
      thesis_edits: { action: "submit_inputs", symbol: result.symbol, horizon: result.horizon, risk_budget: result.risk_budget },
    });
  };

  const handleCancel = (event: MouseEvent<HTMLButtonElement>) => {
    setValidationError(null);
    sendThesisResolution(event.nativeEvent.isTrusted, card, canAct, onResolveHitl, { decision: "cancel", fallback_state: "needs_input" });
  };

  return (
    <form className="agent-hitl-form-wrap" onSubmit={handleSubmit}>
      <ThesisInputFields values={values} disabled={card.state === "submitting"} errorId={displayError ? errorId : undefined} onChange={updateFields} />
      {displayError && <p id={errorId} className="agent-hitl-error" role={validationError ? "alert" : undefined}>{displayError}</p>}
      <p className="agent-hitl-safety">Builds local draft alternatives only — nothing is sent to IBKR.</p>
      <footer className="agent-hitl-actions">
        <button type="submit" className="agent-hitl-confirm" disabled={!canAct}>Build 3 alternatives</button>
        <button type="button" className="agent-hitl-cancel" disabled={!canAct} onClick={handleCancel}>Cancel</button>
      </footer>
    </form>
  );
}

interface AlternativeRowProps {
  alt: ThesisAlternativeSummary;
  checked: boolean;
  disabled: boolean;
  errorId?: string;
  onToggle: (name: ThesisAlternativeName) => void;
}

function ThesisAlternativeRow({ alt, checked, disabled, errorId, onToggle }: AlternativeRowProps) {
  const descId = useId();
  const title = alt.instrument === "option" && alt.contract ? `${alt.name} · ${alt.contract}` : alt.name;
  const headline = alt.available ? formatAlternativeHeadline(alt) : null;
  const targets =
    alt.available && alt.targets.length > 0
      ? `Targets ${alt.targets.map((t) => formatMarketDollar(t) ?? t).join(", ")}`
      : null;
  const describedBy = [descId, errorId].filter(Boolean).join(" ") || undefined;
  return (
    <label className="agent-thesis-alt" data-available={String(alt.available)}>
      <input type="checkbox" checked={alt.available && checked} disabled={disabled || !alt.available}
        aria-describedby={describedBy} onChange={() => onToggle(alt.name)} />
      <div className="agent-thesis-alt-body">
        <span className="agent-thesis-alt-title">{title}</span>
        <span id={descId} className="agent-thesis-alt-details">
          {headline && <span className="agent-thesis-alt-meta">{headline}</span>}
          {targets && <span className="agent-thesis-alt-meta">{targets}</span>}
          {!alt.available && alt.reason && <span className="agent-thesis-alt-meta">{alt.reason}</span>}
        </span>
      </div>
    </label>
  );
}

function ThesisSelectStage({ card, onResolveHitl }: ThesisBuilderCardProps) {
  const errorId = useId();
  const [selected, setSelected] = useState<ThesisAlternativeName[]>(() => defaultSelectedAlternatives(card.alternatives, card.horizon));
  const [validationError, setValidationError] = useState<string | null>(null);
  const [dismissedServerErr, setDismissedServerErr] = useState<string | null>(null);
  const canAct = card.state === "select_alternatives" && Boolean(card.interrupt_id) && Boolean(onResolveHitl);
  const serverErrKey = card.error_message ? `${card.interrupt_id ?? ""}:${card.error_message}` : null;
  const serverError = serverErrKey && serverErrKey !== dismissedServerErr ? card.error_message ?? null : null;
  const displayError = validationError ?? serverError;

  const toggle = (name: ThesisAlternativeName) => {
    setValidationError(null);
    if (serverErrKey) setDismissedServerErr(serverErrKey);
    setSelected((prev) => (prev.includes(name) ? prev.filter((item) => item !== name) : [...prev, name]));
  };

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!event.nativeEvent.isTrusted || !canAct) return;
    const result = validateSelectedAlternatives(selected, card.alternatives);
    if (!result.ok) return setValidationError(result.error);
    sendThesisResolution(true, card, canAct, onResolveHitl, {
      decision: "confirm", fallback_state: "select_alternatives",
      thesis_edits: { action: "confirm_selection", selected_alternatives: result.selected },
    });
  };

  const resolve = (event: MouseEvent<HTMLButtonElement>, decision: "confirm" | "cancel", thesis_edits?: HitlResolutionInput["thesis_edits"]) =>
    sendThesisResolution(event.nativeEvent.isTrusted, card, canAct, onResolveHitl, { decision, fallback_state: "select_alternatives", thesis_edits });

  return (
    <form className="agent-hitl-form-wrap" onSubmit={handleSubmit}>
      <ThesisMarketBar market={card.market} />
      <div className="agent-thesis-alts" role="group" aria-label="Plan alternatives">
        {card.alternatives.map((alt) => (
          <ThesisAlternativeRow key={alt.name} alt={alt} checked={selected.includes(alt.name)}
            disabled={card.state === "submitting"} errorId={displayError ? errorId : undefined} onToggle={toggle} />
        ))}
      </div>
      {displayError && <p id={errorId} className="agent-hitl-error" role={validationError ? "alert" : undefined}>{displayError}</p>}
      <p className="agent-hitl-safety">Saves selected local drafts only — nothing is sent to IBKR.</p>
      <footer className="agent-hitl-actions">
        <button type="submit" className="agent-hitl-confirm" disabled={!canAct}>Save selected drafts</button>
        <button type="button" className="agent-hitl-cancel" disabled={!canAct} onClick={(e) => resolve(e, "confirm", { action: "revise_inputs" })}>Change inputs</button>
        <button type="button" className="agent-hitl-cancel" disabled={!canAct} onClick={(e) => resolve(e, "cancel")}>Cancel</button>
      </footer>
    </form>
  );
}

function ThesisSettledSummary({ card }: { card: ThesisBuilderCardType }) {
  if (card.state === "cancelled") {
    return <p className="agent-inline-card-empty">Thesis builder cancelled — nothing was saved.</p>;
  }
  if (card.state === "unavailable") {
    return <p className="agent-inline-card-empty">{card.error_message ?? "Thesis builder unavailable."}</p>;
  }
  return (
    <>
      <p className="agent-inline-card-empty">Saved {card.saved_names.join(", ")} for {card.symbol}. Nothing was sent to IBKR.</p>
      <footer className="agent-inline-card-foot">
        <Link to="/plans" className="agent-inline-card-link">Open Plans</Link>
      </footer>
    </>
  );
}

export function ThesisBuilderCard({ card, onResolveHitl }: ThesisBuilderCardProps) {
  const cardRef = useRef<HTMLElement>(null);
  const lastStage = useRef<ThesisBuilderState>(card.state);
  if (card.state !== "submitting") lastStage.current = card.state;
  const activeStage = card.state === "submitting" ? lastStage.current : card.state;
  useCardSettleFocus(cardRef, card.state);
  const badge = resolveThesisBadge(card);
  const showInputs = activeStage === "needs_input";
  const showSelect = activeStage === "select_alternatives";
  return (
    <article ref={cardRef} tabIndex={-1} className="agent-inline-card agent-hitl-card agent-thesis-card" data-kind="thesis_builder" data-state={card.state} aria-label={`${card.symbol || "Trade"} thesis builder`}>
      <header className="agent-inline-card-head">
        <div className="agent-inline-card-title">
          <strong className="agent-inline-card-symbol">{card.symbol || "Thesis"}</strong>
          <span className="agent-inline-card-kind">Thesis builder</span>
        </div>
        <span className="agent-inline-badge" data-tone={badge.tone}>{badge.label}</span>
      </header>
      <ThesisHintsBlock card={card} />
      {showInputs && <ThesisInputsStage key={`${card.id}:inputs`} card={card} onResolveHitl={onResolveHitl} />}
      {showSelect && <ThesisSelectStage key={`${card.id}:select`} card={card} onResolveHitl={onResolveHitl} />}
      {!showInputs && !showSelect && <ThesisSettledSummary card={card} />}
    </article>
  );
}

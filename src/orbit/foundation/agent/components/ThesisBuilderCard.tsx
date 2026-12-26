import { type MouseEvent, useState } from "react";
import { Link } from "react-router-dom";
import type { BentoTone } from "@/types/agentDock";
import type {
  DraftHorizon,
  HitlResolutionInput,
  ThesisAlternativeName,
  ThesisAlternativeSummary,
  ThesisBuilderCard as ThesisBuilderCardType,
  ThesisMarketSummary,
} from "@/types/agentInlineCards";
import {
  defaultSelectedAlternatives,
  formatAlternativeHeadline,
  type ThesisInputFormValues,
  validateSelectedAlternatives,
  validateThesisInputs,
} from "../domain/thesisCardValidation";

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
  event: MouseEvent<HTMLButtonElement>,
  card: ThesisBuilderCardType,
  canAct: boolean,
  onResolveHitl: ThesisBuilderCardProps["onResolveHitl"],
  payload: Pick<HitlResolutionInput, "decision" | "fallback_state" | "thesis_edits">,
): void {
  if (!event.nativeEvent.isTrusted || !canAct || !card.interrupt_id || !onResolveHitl) return;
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
        <p key={`${idx}-${warning}`} className="agent-thesis-warning" role="status">{warning}</p>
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
  const maxRisk = formatMarketDollar(market.max_risk);
  return (
    <dl className="agent-hitl-sizing agent-thesis-market" aria-label="Verified market summary">
      <div className="agent-hitl-sizing-item"><dt>IBKR bid / ask</dt><dd>{quote}</dd></div>
      {market.typical_move && <div className="agent-hitl-sizing-item"><dt>Typical move</dt><dd>{market.typical_move}</dd></div>}
      {maxRisk && <div className="agent-hitl-sizing-item"><dt>Max risk</dt><dd>{maxRisk}</dd></div>}
    </dl>
  );
}

interface ThesisInputFieldsProps {
  values: ThesisInputFormValues;
  disabled: boolean;
  onChange: (next: Partial<ThesisInputFormValues>) => void;
}

function ThesisInputFields({ values, disabled, onChange }: ThesisInputFieldsProps) {
  return (
    <div className="agent-hitl-form">
      <label className="agent-hitl-field">
        <span>Ticker</span>
        <input type="text" aria-label="Thesis ticker" maxLength={10} value={values.symbol} disabled={disabled} onChange={(e) => onChange({ symbol: e.target.value.toUpperCase() })} />
      </label>
      <label className="agent-hitl-field">
        <span>Hold length</span>
        <select aria-label="Thesis horizon" value={values.horizon} disabled={disabled} onChange={(e) => onChange({ horizon: e.target.value as DraftHorizon })}>
          <option value="intraday">Intraday</option>
          <option value="swing">Swing</option>
        </select>
      </label>
      <label className="agent-hitl-field agent-hitl-field-wide">
        <span>Risk budget ($)</span>
        <input type="number" step="0.01" aria-label="Thesis risk budget ($)" value={values.riskBudget} disabled={disabled} onChange={(e) => onChange({ riskBudget: e.target.value })} />
      </label>
    </div>
  );
}

function ThesisInputsStage({ card, onResolveHitl }: ThesisBuilderCardProps) {
  const [values, setValues] = useState<ThesisInputFormValues>({
    symbol: card.symbol ?? "",
    horizon: card.horizon ?? "swing",
    riskBudget: card.risk_budget ?? "",
  });
  const [validationError, setValidationError] = useState<string | null>(null);
  const canAct = card.state === "needs_input" && Boolean(card.interrupt_id) && Boolean(onResolveHitl);
  const displayError = validationError ?? card.error_message ?? null;

  const handleSubmit = (event: MouseEvent<HTMLButtonElement>) => {
    if (!event.nativeEvent.isTrusted || !canAct) return;
    const result = validateThesisInputs(values, card.market?.max_risk);
    if (!result.ok) return setValidationError(result.error);
    setValidationError(null);
    sendThesisResolution(event, card, canAct, onResolveHitl, {
      decision: "confirm",
      fallback_state: "needs_input",
      thesis_edits: { action: "submit_inputs", symbol: result.symbol, horizon: result.horizon, risk_budget: result.risk_budget },
    });
  };

  const handleCancel = (event: MouseEvent<HTMLButtonElement>) => {
    setValidationError(null);
    sendThesisResolution(event, card, canAct, onResolveHitl, { decision: "cancel", fallback_state: "needs_input" });
  };

  return (
    <>
      <ThesisInputFields values={values} disabled={card.state === "submitting"} onChange={(next) => { setValidationError(null); setValues((prev) => ({ ...prev, ...next })); }} />
      {displayError && <p className="agent-hitl-error" role="alert">{displayError}</p>}
      <footer className="agent-hitl-actions">
        <button type="button" className="agent-hitl-confirm" disabled={!canAct} onClick={handleSubmit}>Build 3 alternatives</button>
        <button type="button" className="agent-hitl-cancel" disabled={!canAct} onClick={handleCancel}>Cancel</button>
      </footer>
    </>
  );
}

interface AlternativeRowProps {
  alt: ThesisAlternativeSummary;
  checked: boolean;
  disabled: boolean;
  onToggle: (name: ThesisAlternativeName) => void;
}

function ThesisAlternativeRow({ alt, checked, disabled, onToggle }: AlternativeRowProps) {
  const title = alt.instrument === "option" && alt.contract ? `${alt.name} · ${alt.contract}` : alt.name;
  const headline = alt.available ? formatAlternativeHeadline(alt) : null;
  const targets =
    alt.available && alt.targets.length > 0
      ? `Targets ${alt.targets.map((t) => formatMarketDollar(t) ?? t).join(", ")}`
      : null;
  return (
    <label className="agent-thesis-alt" data-available={String(alt.available)}>
      <input type="checkbox" aria-label={`Select ${alt.name} draft`} checked={alt.available && checked} disabled={disabled || !alt.available} onChange={() => onToggle(alt.name)} />
      <div className="agent-thesis-alt-body">
        <span className="agent-thesis-alt-title">{title}</span>
        {headline && <span className="agent-thesis-alt-meta">{headline}</span>}
        {targets && <span className="agent-thesis-alt-meta">{targets}</span>}
        {!alt.available && alt.reason && <span className="agent-thesis-alt-meta">{alt.reason}</span>}
      </div>
    </label>
  );
}

function ThesisSelectActions({ enabled, onSave, onRevise, onCancel }: {
  enabled: boolean;
  onSave: (event: MouseEvent<HTMLButtonElement>) => void;
  onRevise: (event: MouseEvent<HTMLButtonElement>) => void;
  onCancel: (event: MouseEvent<HTMLButtonElement>) => void;
}) {
  return (
    <footer className="agent-hitl-actions">
      <button type="button" className="agent-hitl-confirm" disabled={!enabled} onClick={onSave}>Save selected drafts</button>
      <button type="button" className="agent-hitl-cancel" disabled={!enabled} onClick={onRevise}>Change inputs</button>
      <button type="button" className="agent-hitl-cancel" disabled={!enabled} onClick={onCancel}>Cancel</button>
    </footer>
  );
}

function ThesisSelectStage({ card, onResolveHitl }: ThesisBuilderCardProps) {
  const [selected, setSelected] = useState<ThesisAlternativeName[]>(() => defaultSelectedAlternatives(card.alternatives, card.horizon));
  const [validationError, setValidationError] = useState<string | null>(null);
  const canAct = card.state === "select_alternatives" && Boolean(card.interrupt_id) && Boolean(onResolveHitl);
  const displayError = validationError ?? card.error_message ?? null;

  const toggle = (name: ThesisAlternativeName) => {
    setValidationError(null);
    setSelected((prev) => (prev.includes(name) ? prev.filter((item) => item !== name) : [...prev, name]));
  };

  const handleSave = (event: MouseEvent<HTMLButtonElement>) => {
    if (!event.nativeEvent.isTrusted || !canAct) return;
    const result = validateSelectedAlternatives(selected, card.alternatives);
    if (!result.ok) return setValidationError(result.error);
    sendThesisResolution(event, card, canAct, onResolveHitl, { decision: "confirm", fallback_state: "select_alternatives", thesis_edits: { action: "confirm_selection", selected_alternatives: result.selected } });
  };

  const resolve = (event: MouseEvent<HTMLButtonElement>, decision: "confirm" | "cancel", thesis_edits?: HitlResolutionInput["thesis_edits"]) =>
    sendThesisResolution(event, card, canAct, onResolveHitl, { decision, fallback_state: "select_alternatives", thesis_edits });

  return (
    <>
      <ThesisMarketBar market={card.market} />
      <div className="agent-thesis-alts" role="group" aria-label="Plan alternatives">
        {card.alternatives.map((alt) => (
          <ThesisAlternativeRow key={alt.name} alt={alt} checked={selected.includes(alt.name)} disabled={card.state === "submitting"} onToggle={toggle} />
        ))}
      </div>
      {displayError && <p className="agent-hitl-error" role="alert">{displayError}</p>}
      <p className="agent-hitl-safety">Saves selected local drafts only — nothing is sent to IBKR.</p>
      <ThesisSelectActions enabled={canAct} onSave={handleSave} onRevise={(e) => resolve(e, "confirm", { action: "revise_inputs" })} onCancel={(e) => resolve(e, "cancel")} />
    </>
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
  const badge = resolveThesisBadge(card);
  const showInputs = card.state === "needs_input" || (card.state === "submitting" && card.alternatives.length === 0);
  const showSelect = card.state === "select_alternatives" || (card.state === "submitting" && card.alternatives.length > 0);
  const stageKey = card.interrupt_id ?? card.id;
  return (
    <article className="agent-inline-card agent-hitl-card agent-thesis-card" data-kind="thesis_builder" data-state={card.state} aria-label={`${card.symbol || "Trade"} thesis builder`}>
      <header className="agent-inline-card-head">
        <div className="agent-inline-card-title">
          <strong className="agent-inline-card-symbol">{card.symbol || "Thesis"}</strong>
          <span className="agent-inline-card-kind">Thesis builder</span>
        </div>
        <span className="agent-inline-badge" data-tone={badge.tone}>{badge.label}</span>
      </header>
      <ThesisHintsBlock card={card} />
      {showInputs && <ThesisInputsStage key={stageKey} card={card} onResolveHitl={onResolveHitl} />}
      {showSelect && <ThesisSelectStage key={stageKey} card={card} onResolveHitl={onResolveHitl} />}
      {!showInputs && !showSelect && <ThesisSettledSummary card={card} />}
    </article>
  );
}

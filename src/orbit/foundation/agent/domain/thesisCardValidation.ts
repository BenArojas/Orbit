import type {
  DraftHorizon,
  ThesisAlternativeName,
  ThesisAlternativeSummary,
} from "@/types/agentInlineCards";

export interface ThesisInputFormValues {
  symbol: string;
  horizon: DraftHorizon;
  riskBudget: string;
}

const TICKER_PATTERN = /^[A-Z][A-Z0-9.]{0,9}$/;

function parsePositiveFinite(raw: string): number | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const parsed = Number(trimmed);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : null;
}

function formatDollar(value: string): string {
  return value.startsWith("$") ? value : `$${value}`;
}

export function validateThesisInputs(
  values: ThesisInputFormValues,
  maxRisk?: string | null,
): { ok: true; symbol: string; horizon: DraftHorizon; risk_budget: string } | { ok: false; error: string } {
  const symbol = values.symbol.trim().toUpperCase();
  if (!TICKER_PATTERN.test(symbol)) {
    return { ok: false, error: "Enter a valid US stock ticker." };
  }
  const riskValue = parsePositiveFinite(values.riskBudget);
  if (riskValue == null) {
    return { ok: false, error: "Risk budget must be a positive number." };
  }
  if (maxRisk != null) {
    const maxRiskValue = parsePositiveFinite(maxRisk);
    if (maxRiskValue != null && riskValue > maxRiskValue) {
      return { ok: false, error: `Risk budget exceeds your $${maxRisk} maximum risk guardrail.` };
    }
  }
  return { ok: true, symbol, horizon: values.horizon, risk_budget: values.riskBudget.trim() };
}

export function defaultSelectedAlternatives(
  alternatives: readonly ThesisAlternativeSummary[],
  horizon?: DraftHorizon | null,
): ThesisAlternativeName[] {
  const availableNames = alternatives.filter((alt) => alt.available).map((alt) => alt.name);
  const preferred: ThesisAlternativeName | null =
    horizon === "intraday" ? "Intraday" : horizon === "swing" ? "Swing" : null;
  if (preferred && availableNames.includes(preferred)) {
    return [preferred];
  }
  return availableNames;
}

export function validateSelectedAlternatives(
  selected: readonly ThesisAlternativeName[],
  alternatives: readonly ThesisAlternativeSummary[],
): { ok: true; selected: ThesisAlternativeName[] } | { ok: false; error: string } {
  const availableSet = new Set(
    alternatives.filter((alt) => alt.available).map((alt) => alt.name),
  );
  const deduped: ThesisAlternativeName[] = [];
  for (const name of selected) {
    if (availableSet.has(name) && !deduped.includes(name)) {
      deduped.push(name);
    }
  }
  if (deduped.length === 0) {
    return { ok: false, error: "Select at least one available alternative to save." };
  }
  return { ok: true, selected: deduped };
}

export function formatAlternativeHeadline(alt: ThesisAlternativeSummary): string {
  const isOption = alt.instrument === "option";
  const parts: string[] = [];
  if (alt.quantity != null) {
    const unit = isOption
      ? alt.quantity === 1 ? "contract" : "contracts"
      : alt.quantity === 1 ? "share" : "shares";
    parts.push(
      alt.entry ? `${alt.quantity} ${unit} at ${formatDollar(alt.entry)}` : `${alt.quantity} ${unit}`,
    );
  } else if (alt.entry) {
    parts.push(`entry ${formatDollar(alt.entry)}`);
  }
  if (!isOption && alt.stop) {
    parts.push(`stop ${formatDollar(alt.stop)}`);
  }
  if (alt.planned_risk) {
    parts.push(`risk ${formatDollar(alt.planned_risk)}`);
  }
  return parts.join(" · ");
}

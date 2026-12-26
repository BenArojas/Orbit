import type {
  AlertDirection,
  DraftHorizon,
  HitlAlertEdits,
  HitlDraftEdits,
} from "@/types/agentInlineCards";

export interface AlertFormValues {
  name: string;
  price: string;
  direction: AlertDirection;
}

export interface DraftFormValues {
  horizon: DraftHorizon;
  riskBudget: string;
  trigger: string;
  entry: string;
  stop: string;
  targetsText: string;
}

function parsePositiveNumber(raw: string): number | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const parsed = Number(trimmed);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : null;
}

function checkMaxRisk(riskValue: number, maxRisk?: string | null): string | null {
  if (maxRisk == null) return null;
  const maxRiskValue = parsePositiveNumber(maxRisk);
  if (maxRiskValue == null || riskValue <= maxRiskValue) return null;
  return `Risk budget exceeds your $${maxRisk} maximum risk guardrail.`;
}

function parseTargets(
  raw: string,
  entryValue: number,
): { ok: true; targets: string[] } | { ok: false; error: string } {
  const parts = raw
    .split(/[,/]+/)
    .map((part) => part.trim())
    .filter(Boolean);
  for (const part of parts) {
    const num = parsePositiveNumber(part);
    if (num == null) return { ok: false, error: "Targets must be positive numbers." };
    if (num <= entryValue) return { ok: false, error: "Targets must be above entry." };
  }
  return { ok: true, targets: parts };
}

export function validateAlertEdits(
  values: AlertFormValues,
): { ok: true; edits: HitlAlertEdits } | { ok: false; error: string } {
  const name = values.name.trim();
  if (!name) return { ok: false, error: "Alert name is required." };
  if (name.length > 120) return { ok: false, error: "Alert name must be 120 characters or fewer." };
  const price = parsePositiveNumber(values.price);
  if (price == null) return { ok: false, error: "Alert price must be a positive number." };
  return { ok: true, edits: { name, price, direction: values.direction } };
}

export function validateDraftEdits(
  values: DraftFormValues,
  maxRisk?: string | null,
): { ok: true; edits: HitlDraftEdits } | { ok: false; error: string } {
  const riskValue = parsePositiveNumber(values.riskBudget);
  if (riskValue == null) return { ok: false, error: "Risk budget must be a positive number." };
  const maxRiskError = checkMaxRisk(riskValue, maxRisk);
  if (maxRiskError) return { ok: false, error: maxRiskError };
  const entryValue = parsePositiveNumber(values.entry);
  if (entryValue == null) return { ok: false, error: "Entry price must be a positive number." };
  const stopValue = parsePositiveNumber(values.stop);
  if (stopValue == null) return { ok: false, error: "Stop price must be a positive number." };
  if (stopValue >= entryValue) return { ok: false, error: "Stop must be below entry." };
  const triggerTrimmed = values.trigger.trim();
  if (triggerTrimmed && parsePositiveNumber(triggerTrimmed) == null) {
    return { ok: false, error: "Trigger price must be a positive number." };
  }
  const targetResult = parseTargets(values.targetsText, entryValue);
  if (!targetResult.ok) return targetResult;
  const edits: HitlDraftEdits = {
    horizon: values.horizon,
    risk_budget: values.riskBudget.trim(),
    ...(triggerTrimmed ? { trigger: triggerTrimmed } : {}),
    entry: values.entry.trim(),
    stop: values.stop.trim(),
    targets: targetResult.targets,
  };
  return { ok: true, edits };
}

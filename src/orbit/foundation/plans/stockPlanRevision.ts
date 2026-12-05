import type { ChartPlanDraftFields, ChartPlanInstrument } from "@/types/chartPlanDraft";
import { plansApi, type Plan } from "./api";

export function stockPlanFields(plan: Plan, instrument: ChartPlanInstrument): ChartPlanDraftFields {
  const draft = plan.draft;
  return { conid: draft.conid, symbol: instrument.symbol, entry: draft.entry, stop: draft.stop ?? "",
    riskBudget: draft.risk_budget, targets: draft.targets.length ? draft.targets : [""], trigger: draft.trigger ?? "",
    horizon: draft.horizon, playbook: draft.playbook, watching: draft.watching, entryExpiresAt: draft.entry_expires_at,
    direction: draft.direction ?? "long", executionStyle: draft.execution_style ?? "standard" };
}

export function reviseStockPlan(plan: Plan, fields: ChartPlanDraftFields) {
  return plansApi.revise(plan, {
    ...plan.draft, entry: fields.entry.trim(), stop: fields.stop.trim() || null, trigger: fields.trigger.trim() || null,
    targets: fields.targets.map((target) => target.trim()).filter(Boolean), risk_budget: fields.riskBudget.trim(),
    horizon: fields.horizon, playbook: fields.playbook, watching: fields.watching, entry_expires_at: fields.entryExpiresAt,
    direction: fields.direction ?? "long", execution_style: fields.executionStyle ?? "standard",
  });
}

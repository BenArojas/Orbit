import type { Plan } from "../api";
import { playbookNames } from "../../ideas/api";
import type {
  ScenarioAlternative, ScenarioBranchCreate, ScenarioDraft, ScenarioTreeCreate, ScenarioTreeRecord,
} from "@/types/scenarios";

export function underlying(plan?: Plan) {
  const d = plan?.draft;
  if (!d) return null;
  if (d.instrument === "stock") return { conid: d.conid, symbol: "" };
  const ref = d.spread ?? d.option_anchor;
  if (!ref || (d.option_anchor && (d.option_anchor.underlying_conid !== ref.underlying_conid ||
    d.option_anchor.underlying_symbol !== ref.underlying_symbol))) return null;
  return { conid: ref.underlying_conid, symbol: ref.underlying_symbol };
}

export function compatiblePlans(plans: readonly Plan[], conid: number, used: string[]) {
  return plans.filter(p => underlying(p)?.conid === conid && !used.includes(p.id));
}

export function newAlternative(): ScenarioAlternative {
  return { planId: "", label: "", price: "", condition: "above" };
}

export function planLabel(plan?: Plan) {
  if (!plan) return "";
  const d = plan.draft;
  if (d.playbook) return playbookNames[d.playbook];
  if (d.spread) return d.spread.spread_type === "bull_call" ? "Call spread" : "Put spread";
  if (d.instrument === "option") return "Option";
  if (d.trigger) return d.direction === "short" ? "Breakdown" : "Breakout";
  return d.direction === "short" ? "Short limit" : "Buy limit";
}

export function suggestedAlternative(plan?: Plan): ScenarioAlternative {
  if (!plan) return newAlternative();
  const d = plan.draft;
  const anchor = d.option_anchor;
  const above = d.direction === "short" ? !d.trigger : !!d.trigger;
  return {
    planId: plan.id, label: planLabel(plan),
    price: anchor?.trigger_price ?? (d.instrument === "stock" ? d.trigger ?? d.entry : ""),
    condition: anchor?.trigger_condition ?? (above ? "above" : "below"),
  };
}

export function primarySelection(plans: Plan[], primaryPlanId: string) {
  const primary = plans.find(p => p.id === primaryPlanId);
  const choices = compatiblePlans(plans, underlying(primary)?.conid ?? 0, [primaryPlanId]);
  return { primaryPlanId, primaryLabel: planLabel(primary),
    alternatives: [suggestedAlternative(choices.length === 1 ? choices[0] : undefined)] };
}

export function scenarioName(draft: ScenarioDraft, symbol: string) {
  return draft.name || (symbol ? `${symbol} · ${draft.primaryLabel || "Scenario"}` : "");
}

export function initialScenario(tree?: ScenarioTreeRecord): ScenarioDraft {
  return {
    name: tree?.name ?? "", primaryPlanId: tree?.root_plan_id ?? "",
    primaryLabel: tree?.nodes.find(n => n.branch_kind === "primary")?.label ?? "",
    alternatives: [newAlternative()],
  };
}

export function buildAlternative(input: ScenarioAlternative): ScenarioBranchCreate {
  if (!input.planId || !input.label.trim()) throw new Error("Choose a plan and label each alternative.");
  const price = input.price.trim();
  if (!/^(?:\d+(?:\.\d{0,8})?|\.\d{1,8})$/.test(price) || !(Number(price) > 0 && Number(price) < 1e10))
    throw new Error("Enter a positive underlying price with up to eight decimal places.");
  return { plan_id: input.planId, label: input.label.trim(), branch_kind: "conditional",
    trigger_price: price, trigger_condition: input.condition };
}

export function buildScenario(draft: ScenarioDraft, plans: readonly Plan[], symbol: string): Required<ScenarioTreeCreate> {
  const primary = underlying(plans.find(p => p.id === draft.primaryPlanId));
  if (!primary || !symbol.trim()) throw new Error("Verify the primary plan’s underlying first.");
  if (!draft.name.trim() || !draft.primaryLabel.trim()) throw new Error("Enter a name and primary label.");
  if (!draft.alternatives.length || draft.alternatives.length > 6) throw new Error("Choose one to six alternatives.");
  const used = [draft.primaryPlanId];
  const branches = draft.alternatives.map(input => {
    const branch = buildAlternative(input);
    if (!compatiblePlans(plans, primary.conid, used).some(p => p.id === input.planId))
      throw new Error("Choose distinct plans for the same underlying.");
    used.push(input.planId);
    return branch;
  });
  return {
    name: draft.name.trim(), primary_plan_id: draft.primaryPlanId, primary_label: draft.primaryLabel.trim(),
    underlying_conid: primary.conid, underlying_symbol: symbol.trim().toUpperCase(), branches,
  };
}

export function planDescription(plan: Plan, symbol?: string, compact = false) {
  const d = plan.draft;
  const ref = underlying(plan);
  const asset = ref?.symbol || symbol || `Contract ${d.conid}`;
  const kind = d.instrument === "stock" ? (d.direction === "short" ? "Short" : "Stock")
    : d.spread ? `${d.spread.long_strike}/${d.spread.short_strike} spread` : `Option ${d.conid}`;
  const label = `${asset} · ${kind} · $${d.entry} · ${d.horizon}`;
  return compact ? label : `${label} · rev ${plan.revision}`;
}

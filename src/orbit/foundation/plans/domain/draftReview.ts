import type { ReviewFinding } from "@/types/agentReview";
import type { ChartPlanDraftFields } from "@/types/chartPlanDraft";
import type { Draft, Size } from "../api";
import { validDraftPrice } from "../useChartPlanDraft";

function finding(code: string, title: string, detail: string, field: string, recheck: string,
  severity: ReviewFinding["severity"] = "info"): ReviewFinding {
  return { code, title, detail, field, recheck, severity, node_id: null, evidence: [] };
}

function positive(value: string | null | undefined) {
  return !!value && validDraftPrice(value) && Number(value) > 0;
}

export function stockDraftFindings(fields: ChartPlanDraftFields, size?: Size): ReviewFinding[] {
  const facts: ReviewFinding[] = [];
  const short = fields.direction === "short";
  const entry = Number(fields.entry);
  const target1 = Number(fields.targets[0]);
  const target2 = Number(fields.targets[1]);
  if (!positive(fields.entry)) {
    facts.push(finding("entry", "Entry is incomplete", "A positive entry limit is required.", "entry", "Confirm the entry limit.", "warning"));
  }
  if (!positive(fields.stop) || (positive(fields.entry) && (short ? Number(fields.stop) <= entry : Number(fields.stop) >= entry))) {
    const side = short ? "above" : "below";
    facts.push(finding("stop", "Protective stop needs review", `The stop for a ${short ? "short" : "long"} plan belongs ${side} the entry.`, "stop", "Compare the stop with the entry limit.", "warning"));
  }
  const targetsOrdered = short
    ? target1 < entry && (!target2 || target2 < target1)
    : target1 > entry && (!target2 || target2 > target1);
  if (!positive(fields.targets[0]) || (positive(fields.entry) && !targetsOrdered)) {
    facts.push(finding("targets", "Targets need review", "Targets must extend in the profitable direction from the entry.", "targets", "Check target order and direction against the entry.", "warning"));
  }
  if (fields.trigger && (!positive(fields.trigger) || (positive(fields.entry) && (short ? Number(fields.trigger) < entry : Number(fields.trigger) > entry)))) {
    facts.push(finding("trigger", "Trigger and limit differ", "A breakout limit must allow an entry at its trigger level.", "trigger", "Compare the trigger with the draft limit.", "warning"));
  }
  const risk = size ? `The current sizing preview shows $${size.planned_risk} in price-to-stop risk.`
    : "An estimate needs a valid budget, entry, and stop.";
  facts.push(finding("risk_budget", "Draft price-to-stop risk", risk, "risk_budget", "Confirm the budget after the sizing preview updates."));
  return facts;
}

export function optionDraftFindings(draft: Draft, size?: Size): ReviewFinding[] {
  const spread = draft.instrument === "option_spread";
  const title = spread ? "Vertical spread net debit" : "Long option premium";
  const detail = size ? `The current sizing preview shows $${size.planned_risk} at risk.`
    : "Select a contract and enter a positive limit and risk budget to calculate risk.";
  return [
    finding("option_cost", title, detail, "entry", "Confirm the premium or net debit and the risk budget."),
    finding("option_anchor", "Underlying and premium", "Underlying price conditions and option premium risk are separate inputs.",
      "option_anchor", "Check any underlying invalidation condition separately from the premium."),
  ];
}

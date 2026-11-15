import { ApiError, sidecarRequest } from "@/lib/sidecarClient";
import type { PlaybookId } from "../ideas/api";

export interface Draft {
  conid: number; instrument: "stock" | "option"; entry: string; trigger: string | null;
  stop: string | null; targets: string[]; risk_budget: string; horizon: "intraday" | "swing";
  entry_expires_at: string | null; playbook: PlaybookId | null; watching: boolean;
}
export interface Plan { id: string; revision: number; draft: Draft; created_at: string }
export interface Size { quantity: number; unit_risk: string; planned_risk: string; notional: string; risk_description: string }
export interface Sized { sizing: Size; symbol: string | null; right: string | null; expiry: string | null; strike: number | null }
export interface RiskRequest { plans: { plan_id: string; revision: number }[]; risk_budget: string }
export interface RiskPreview { items: (Sized & { plan: Plan; draft: Draft })[] }
export interface WatchStatus {
  revision: number; status: "unavailable" | "past_limit" | "at_entry" | "near" | "waiting";
  distance: string | null; reference: string; near_threshold: string; checked_at: string;
  market_data_type: string; regular_hours: boolean; quote: { freshness: string; received_at: string | null };
}
export interface Preview {
  plan: Plan; sizing: Size; eligible: boolean; blocks: string[]; market_data_type: string;
  quote: { received_at: string | null; freshness: string };
  legs: { role: string; quantity: number; order_type: string; tif: string; time_condition?: string }[];
}
export const plansApi = {
  list: () => sidecarRequest<{ items: Plan[] }>("GET", "/engine/plans"),
  size: (draft: Draft) => sidecarRequest<Sized>("POST", "/engine/size", draft),
  create: (draft: Draft) => sidecarRequest<Plan>("POST", "/engine/plans", draft),
  revise: (plan: Plan, draft: Draft) => sidecarRequest<Plan>("POST", `/engine/plans/${plan.id}/revisions`, { based_on: plan.revision, accept: true, draft }),
  preview: (plan: Plan) => sidecarRequest<Preview>("POST", `/engine/plans/${plan.id}/preview`, { revision: plan.revision }),
  riskPreview: (request: RiskRequest) => sidecarRequest<RiskPreview>("POST", "/engine/risk-preview", request),
  acceptRisk: (request: RiskRequest) => sidecarRequest<{ items: Plan[] }>("POST", "/engine/risk-revisions", { ...request, accept: true }),
  watchStatus: (plan: Plan) => sidecarRequest<WatchStatus>("GET", `/engine/plans/${plan.id}/watch-status`),
};
export function planError(error: unknown) {
  if (error instanceof ApiError) {
    const detail = error.body.detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) return detail.map((item: { msg?: string }) => item.msg ?? "Invalid field").join("; ");
  }
  return error instanceof Error ? error.message : "Request failed. Nothing was sent to the broker.";
}
export const blockNames: Record<string, string> = {
  quote_not_eligible: "Quote is stale, frozen, unknown, or invalid.",
  spread: "Bid/ask spread is too wide.", chase_limit: "Price is above your entry limit. Do not chase.",
  chase_budget: "Trigger-to-limit gap exceeds your chase allowance.", max_risk: "Risk budget exceeds your per-trade limit.",
  risk_budget_too_small: "Budget cannot buy one share or contract.", unresolved_executions_or_commissions: "Executions or fees need reconciliation.",
  daily_loss: "Daily realized-loss limit reached.", cooldown: "Stop-out cooldown is active.",
  outside_regular_hours: "Outside regular trading hours.", intraday_plan_needs_today_revision: "Review and accept a new intraday revision today.",
  time_exit_reached: "Today's time-exit deadline has passed.", entry_expired: "Entry has expired.",
  buying_power_stale: "Buying-power data is stale.", buying_power_unknown: "Buying power is unavailable.",
  buying_power: "Insufficient buying power.", existing_position_no_averaging: "Already holding this instrument. Averaging down is not supported.",
};

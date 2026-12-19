import { ApiError, sidecarRequest, sidecarStream } from "@/lib/sidecarClient";
import { requestErrorMessage } from "../utils/requestErrorMessage";
import type { WatchStatus, WatchUpdate } from "@/types/planWatch";
import type { PlaybookId } from "../ideas/api";

import type { WhatIfPreview } from "@/types/optionsCopilot";

export interface OptionSpreadSpec {
  spread_type: "bull_call" | "bear_put";
  long_conid: number;
  short_conid: number;
  long_strike: string;
  short_strike: string;
  expiry: string;
  right: "C" | "P";
  underlying_conid: number;
  underlying_symbol: string;
}

export interface OptionAnchorSpec {
  underlying_conid: number;
  underlying_symbol: string;
  direction: "up" | "down";
  trigger_price: string;
  target_price: string;
  stop_price: string | null;
  trigger_condition: "above" | "below";
}

export type ExecutionStyle = "standard" | "adaptive_normal" | "adaptive_urgent" | "midprice";

export interface ShortabilitySnapshot {
  available_shares: number | null;
  status: "shortable" | "hard_to_borrow" | "unavailable";
  eligible: boolean;
  message: string;
}

export interface Draft {
  conid: number; instrument: "stock" | "option" | "option_spread"; entry: string; trigger: string | null;
  stop: string | null; targets: string[]; risk_budget: string; horizon: "intraday" | "swing";
  entry_expires_at: string | null; playbook: PlaybookId | null; watching: boolean;
  direction?: "long" | "short";
  parent_plan_id?: string | null;
  execution_style?: ExecutionStyle;
  spread?: OptionSpreadSpec | null;
  option_anchor?: OptionAnchorSpec | null;
  paper_only?: boolean;
}
export interface OpenOrderRef {
  order_id: number; order_ref: string; status: string; side: string; quantity: number; order_type: string;
}
export interface OrderState {
  status:
    | "not_submitted"
    | "armed"
    | "partially_filled"
    | "open"
    | "closed"
    | "canceled"
    | "guardrail_canceled"
    | "disconnected_at_broker"
    | "interrupted"
    | "interrupted_reconciled_none"
    | "inactive";
  connected: boolean;
  can_cancel: boolean;
  open_orders: OpenOrderRef[];
  at_broker_refs: string[];
  guardrail_reasons: string[];
  message: string | null;
}
export interface Plan { id: string; revision: number; draft: Draft; created_at: string; order_state?: OrderState }
export interface Size {
  quantity: number; unit_risk: string; planned_risk: string; notional: string; risk_description: string;
  max_profit?: string; spread_width?: string; breakeven?: string;
}
export interface Sized { sizing: Size; symbol: string | null; right: string | null; expiry: string | null; strike: number | null }
export interface RiskRequest { plans: { plan_id: string; revision: number }[]; risk_budget: string }
export interface RiskPreview { items: (Sized & { plan: Plan; draft: Draft })[] }
export interface Preview {
  plan: Plan; sizing: Size; eligible: boolean; blocks: string[]; warnings?: string[]; market_data_type: string;
  checked_at?: string;
  quote: { received_at: string | null; freshness: string };
  legs: { role: string; quantity: number; order_type: string; tif: string; time_condition?: string }[];
  order_state?: OrderState;
  execution_note?: string;
  what_if?: WhatIfPreview | null;
  shortability?: ShortabilitySnapshot | null;
}
export interface SubmissionResult {
  plan: Plan;
  legs: { role?: string; order_ref: string; order_id: number; status: string }[];
  idempotency_key: string;
  duplicate: boolean;
  order_state: OrderState;
}
export interface PrewarmResult {
  plan_id: string;
  conid: number;
  quote_warm: boolean;
  account_warm: boolean;
}
export const plansApi = {
  list: () => sidecarRequest<{ items: Plan[] }>("GET", "/engine/plans"),
  size: (draft: Draft) => sidecarRequest<Sized>("POST", "/engine/size", draft),
  create: (draft: Draft) => sidecarRequest<Plan>("POST", "/engine/plans", draft),
  revise: (plan: Plan, draft: Draft) => sidecarRequest<Plan>("POST", `/engine/plans/${plan.id}/revisions`, { based_on: plan.revision, accept: true, draft }),
  prewarm: (plan: Pick<Plan, "id" | "revision">) =>
    sidecarRequest<PrewarmResult>("POST", `/engine/plans/${plan.id}/prewarm`, { revision: plan.revision }),
  preview: (plan: Plan) => sidecarRequest<Preview>("POST", `/engine/plans/${plan.id}/preview`, { revision: plan.revision }),
  submit: (plan: Plan, idempotency_key: string) =>
    sidecarRequest<SubmissionResult>("POST", `/engine/plans/${plan.id}/submit`, {
      revision: plan.revision, idempotency_key, confirmed_hold: true,
    }),
  cancelEntry: (plan: Plan) =>
    sidecarRequest<{ plan_id: string; canceled: OpenOrderRef[]; order_state: OrderState }>(
      "POST", `/engine/plans/${plan.id}/cancel-entry`, { reason: "owner_cancel" },
    ),
  orderStatus: (plan: Plan) => sidecarRequest<OrderState>("GET", `/engine/plans/${plan.id}/order-status`),
  checkArmedGuardrails: () =>
    sidecarRequest<{ checked_at: string; connected: boolean; canceled: { plan_id: string; reasons: string[] }[]; disconnected_plans: string[]; message?: string | null }>(
      "POST", "/engine/guardrails/check-armed",
    ),
  riskPreview: (request: RiskRequest) => sidecarRequest<RiskPreview>("POST", "/engine/risk-preview", request),
  acceptRisk: (request: RiskRequest) => sidecarRequest<{ items: Plan[] }>("POST", "/engine/risk-revisions", { ...request, accept: true }),
  watchStatus: (plan: Pick<Plan, "id">, signal?: AbortSignal) =>
    sidecarRequest<WatchStatus>("GET", `/engine/plans/${plan.id}/watch-status`, undefined, signal),
  watchUpdates: (plan: Pick<Plan, "id" | "revision">, signal: AbortSignal) =>
    sidecarStream<WatchUpdate>(`/engine/plans/${plan.id}/watch-stream?revision=${plan.revision}`, signal),
  stockConid: (symbol: string, signal?: AbortSignal) =>
    sidecarRequest<{ conid: number }>("GET", `/market/conid/${encodeURIComponent(symbol)}?sec_type=STK`, undefined, signal),
  underlyingConid: (symbol: string, signal?: AbortSignal) =>
    sidecarRequest<{ conid: number }>("GET", `/market/conid/${encodeURIComponent(symbol)}`, undefined, signal),
};
export function planError(error: unknown) {
  if (error instanceof ApiError) {
    const detail = error.body.detail;
    if (typeof detail === "string") return detail;
    if (detail && typeof detail === "object" && !Array.isArray(detail)) {
      const obj = detail as { message?: string; blocks?: string[] };
      const blocks = Array.isArray(obj.blocks) ? obj.blocks.map((b) => blockNames[b] ?? b).join(" ") : "";
      if (obj.message && blocks) return `${obj.message} ${blocks}`;
      if (obj.message) return obj.message;
    }
    if (Array.isArray(detail)) return detail.map((item: { msg?: string }) => item.msg ?? "Invalid field").join("; ");
  }
  return requestErrorMessage(error, "Request failed. Check the current status before trying again.");
}
export const blockNames: Record<string, string> = {
  kill_switch_active: "Kill switch is active; new risk is locked.",
  quote_not_eligible: "Quote is stale, frozen, unknown, or invalid.",
  spread: "Bid/ask spread is too wide.", chase_limit: "Price is above your entry limit. Do not chase.",
  chase_budget: "Trigger-to-limit gap exceeds your chase allowance.", max_risk: "Risk budget exceeds your per-trade limit.",
  risk_budget_too_small: "Budget cannot buy one share or contract.", unresolved_executions_or_commissions: "Executions or fees need reconciliation.",
  daily_loss: "Daily realized-loss limit reached.", cooldown: "Stop-out cooldown is active.",
  outside_regular_hours: "Outside regular trading hours.", intraday_plan_needs_today_revision: "Review and accept a new intraday revision today.",
  time_exit_reached: "Today's time-exit deadline has passed.", entry_expired: "Entry has expired.",
  buying_power_stale: "Buying-power data is stale.", buying_power_unknown: "Buying power is unavailable.",
  buying_power: "Insufficient buying power.", existing_position_no_averaging: "Already holding this instrument. Averaging down is not supported.",
  not_shortable: "Not enough shortable shares available at IBKR (tick 236 check).",
  pyramid_parent_not_at_breakeven: "Move Lot 1's protective stop to breakeven or better before adding Lot 2.",
};

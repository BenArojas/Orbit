import { sidecarRequest } from "@/lib/sidecarClient";
import type { OptionPosition } from "@/types/liveOptions";
import type {
  CancelOptionExit, ConfirmedOptionExit, OptionExitPreview, OptionExitRequest, OptionExitResult, OptionExitStatus,
} from "@/types/optionManagement";
import type { WorkingOrderCancellationStatus } from "@/types/workingOrderCancellation";
import { planError } from "../plans/api";

export interface LiveEvent {
  event_id?: string;
  plan_id?: string;
  symbol?: string;
  kind: string;
  time: string | null;
  summary: string;
}

export interface PartialFillInfo {
  filled: string;
  total: string;
  unfilled: string;
  actual_risk: string;
  planned_risk: string;
  can_cancel_remainder: boolean;
}

export interface Target1ForkInfo {
  active: boolean;
  target_price: string;
  sold_quantity: string;
  realized_pnl: string | null;
  remaining_quantity: string;
  next_target: string;
  can_move_stop_to_entry: boolean;
  default_seconds: number;
}

export interface StopPreset {
  id: string;
  label: string;
  pro_label: string;
  price: string;
  eligible: boolean;
  reason?: string | null;
}

export interface PartialTrimResult {
  plan_id: string;
  trimmed_quantity: string;
  surviving_quantity: string;
  resized_stops: { order_id: number; order_ref: string; quantity: number; status: string }[];
  protection_status: "verified" | "pending_reconcile" | "mismatch" | "unprotected";
}

export interface LiveOrbitTrade {
  plan_id: string;
  revision: number;
  symbol: string;
  conid: number;
  instrument: "stock" | "option" | "option_spread";
  direction?: "long" | "short";
  horizon: "intraday" | "swing";
  playbook: string | null;
  right: string | null;
  expiry: string | null;
  strike: number | null;
  status: string;
  planned_quantity: string;
  filled_quantity: string;
  unfilled_quantity: string;
  open_quantity: string;
  sold_quantity: string;
  avg_entry: string | null;
  current_price: string | null;
  market_data_type: string;
  realized_pnl: string;
  unrealized_pnl: string | null;
  total_pnl: string | null;
  r_multiple?: number | null;
  unrealized_r?: number | null;
  realized_r?: number | null;
  open_risk_at_stop?: string;
  current_stop: string | null;
  min_tick?: string;
  stop_order_ids: number[];
  protection_warning?: string | null;
  can_modify_stop: boolean;
  stop_modify_reason: string | null;
  can_tighten: boolean;
  can_stop_to_entry: boolean;
  can_widen: boolean;
  can_exit: boolean;
  exit_block_reason?: string | null;
  option_position?: OptionPosition;
  can_partial_trim?: boolean;
  can_pyramid_add?: boolean;
  can_cancel_armed: boolean;
  worst_case: string | null;
  worst_case_note: string;
  planned_risk: string;
  targets: { index: number; price: string; filled: boolean }[];
  time_exit: string | null;
  partial_fill: PartialFillInfo | null;
  target1_fork: Target1ForkInfo | null;
  events: LiveEvent[];
  open_orders: { order_id: number; order_ref: string; status: string; side: string; quantity: number; order_type: string }[];
}

export interface LiveHolding {
  conid: number;
  symbol: string;
  label: string;
  sec_type: string;
  is_option: boolean;
  is_orbit: boolean;
  can_exit?: boolean;
  exit_block_reason?: string | null;
  quantity: number;
  avg_cost: string;
  market_price: string | null;
  market_value: string | null;
  unrealized_pnl: string | null;
  unrealized_pct: number | null;
  daily_pnl: string | null;
  vs_spy_3m: number | null;
  expiry: string | null;
  dte: number | null;
  right: string | null;
  strike: number | null;
  multiplier: string;
  at_risk_value: string | null;
  protection_status: "protected" | "no_stop" | "option_defined_risk";
  stop_price: string | null;
  protect_presets?: StopPreset[];
}

export interface WorkingOrder {
  order_id: number;
  conid: number;
  symbol: string;
  side: string;
  quantity: number;
  order_type: string;
  lmt_price: number | null;
  stop_price: number | null;
  status: string;
  kind: "entry" | "protect";
  description: string;
  requires_hold: boolean;
}

export interface LiveSnapshot {
  checked_at: string;
  connected: boolean;
  paper_verified: boolean;
  disconnected_message: string | null;
  guardrails: {
    max_risk: string;
    daily_loss_limit: string;
    realized_loss_today: string;
    cooldown_until: string | null;
    locked: boolean;
    lock_reasons: string[];
  };
  orbit_trades: LiveOrbitTrade[];
  catch_up: {
    events: LiveEvent[];
    unmatched_execution_count: number;
    unmatched_position_changes: { conid: number; symbol: string; broker_quantity: string; orbit_tracked_quantity: string; message: string }[];
    incomplete: boolean;
    has_unmatched: boolean;
  };
  holdings: LiveHolding[];
  working_orders: WorkingOrder[];
  account_summary: {
    cash: string | null;
    buying_power: string | null;
    account_value: string | null;
    invested: string | null;
    day_pnl: string | null;
    total_open_risk_at_stops?: string | null;
    total_open_risk_pct?: number | null;
    open_risk_incomplete?: boolean;
    freshness: string;
  };
}

export interface WidenPreview {
  plan_id: string;
  current_stop: string;
  new_stop: string;
  current_risk: string;
  new_risk: string;
  max_risk: string;
  allowed: boolean;
  blocks: string[];
}

export const liveApi = {
  snapshot: () => sidecarRequest<LiveSnapshot>("GET", "/engine/live"),
  tighten: (planId: string, newStop?: string) =>
    sidecarRequest<{ plan_id: string; old_stop: string; new_stop: string }>(
      "POST", `/engine/live/trades/${planId}/tighten`, newStop ? { new_stop: newStop } : {},
    ),
  stopToEntry: (planId: string) =>
    sidecarRequest<{ plan_id: string; old_stop: string; new_stop: string }>(
      "POST", `/engine/live/trades/${planId}/stop-to-entry`,
    ),
  widenPreview: (planId: string, newStop: string) =>
    sidecarRequest<WidenPreview>("POST", `/engine/live/trades/${planId}/widen-preview`, { new_stop: newStop }),
  widen: (planId: string, payload: { new_stop: string; expected_stop: string; reason: string }) =>
    sidecarRequest<WidenPreview & { reason: string }>(
      "POST", `/engine/live/trades/${planId}/widen`, { ...payload, confirmed_hold: true },
    ),
  resolveFork: (planId: string, choice: "keep" | "stop_to_entry" | "exit", autoExpired = false) =>
    sidecarRequest<{ plan_id: string; choice: string }>(
      "POST", `/engine/live/trades/${planId}/fork`, { choice, auto_expired: autoExpired },
    ),
  exitTrade: (planId: string) =>
    sidecarRequest<{ plan_id: string; quantity: string }>("POST", `/engine/live/trades/${planId}/exit`),
  optionExitStatus: (planId: string) =>
    sidecarRequest<OptionExitStatus>("GET", `/engine/live/option-exits/${encodeURIComponent(planId)}`),
  previewOptionExit: (request: OptionExitRequest) =>
    sidecarRequest<OptionExitPreview>("POST", "/engine/live/option-exits/preview", request),
  submitOptionExit: (request: ConfirmedOptionExit) =>
    sidecarRequest<OptionExitResult>("POST", "/engine/live/option-exits/submit", request),
  cancelOptionExit: (request: CancelOptionExit) =>
    sidecarRequest<OptionExitResult>("POST", "/engine/live/option-exits/cancel", request),
  cancelRemainder: (planId: string) =>
    sidecarRequest<{ plan_id: string; canceled: unknown[] }>("POST", `/engine/live/trades/${planId}/cancel-remainder`),
  flattenOrbit: () =>
    sidecarRequest<{
      scope: "orbit_only";
      canceled_armed: unknown[];
      exited_trades: unknown[];
      skipped_exits: { plan_id: string; symbol: string; reason: string }[];
      untouched_holdings_count: number;
      untouched_working_orders_count: number;
    }>(
      "POST", "/engine/live/flatten-orbit",
    ),
  closeHolding: (conid: number) =>
    sidecarRequest<{ conid: number; symbol: string }>("POST", `/engine/live/holdings/${conid}/close`),
  trimHolding: (conid: number, fraction: "0.25" | "0.30" | "0.50") =>
    sidecarRequest<{ conid: number; symbol: string; trimmed_quantity: string; surviving_quantity: string }>(
      "POST", `/engine/live/holdings/${conid}/trim`, { fraction },
    ),
  stopPresets: (planId: string) =>
    sidecarRequest<{ plan_id: string; presets: StopPreset[] }>("GET", `/engine/live/trades/${planId}/stop-presets`),
  trailingStop: (
    planId: string,
    payload: { order_type: "TRAIL" | "TRAIL LIMIT"; trail_amount?: string; trail_percent?: string; limit_offset?: string },
  ) => sidecarRequest<{ plan_id: string; order_type: string }>("POST", `/engine/live/trades/${planId}/trailing-stop`, payload),
  partialTrim: (planId: string, fraction: "0.25" | "0.30" | "0.50") =>
    sidecarRequest<PartialTrimResult>("POST", `/engine/live/trades/${planId}/trim`, { fraction }),
  protectHolding: (conid: number, stopPrice: string) =>
    sidecarRequest<{ conid: number; symbol: string; stop_price: string }>(
      "POST", `/engine/live/holdings/${conid}/protect`, { stop_price: stopPrice },
    ),
  adoptHolding: (conid: number, payload: { stop: string; targets: string[]; horizon?: "intraday" | "swing" }) =>
    sidecarRequest<{ plan: unknown; stop_order: unknown }>("POST", `/engine/live/holdings/${conid}/adopt`, payload),
  cancelWorkingOrder: (orderId: number, confirmedHold: boolean) =>
    sidecarRequest<{ order_id: number; kind: string; result: WorkingOrderCancellationStatus }>(
      "POST", `/engine/live/working-orders/${orderId}/cancel`, { confirmed_hold: confirmedHold },
    ),
  workingOrderCancellationStatus: (orderId: number, signal?: AbortSignal) =>
    sidecarRequest<WorkingOrderCancellationStatus>(
      "GET", `/engine/live/working-orders/${orderId}/cancellation`, undefined, signal,
    ),
};

export const liveError = planError;

export function fmtSignedMoney(value: string | null): string {
  if (value == null) return "Unavailable";
  const num = Number(value);
  if (!Number.isFinite(num)) return "Unavailable";
  const sign = num > 0 ? "+" : num < 0 ? "-" : "";
  return `${sign}$${Math.abs(num).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function fmtMoney(value: string | null): string {
  if (value == null) return "Unavailable";
  const num = Number(value);
  if (!Number.isFinite(num)) return "Unavailable";
  return `$${num.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

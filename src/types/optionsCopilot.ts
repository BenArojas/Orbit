import type { Draft } from "@/orbit/foundation/plans/api";

export type LiquidityStatus = "liquid" | "wide_spread" | "thin" | "unavailable";

export interface OptionIntentRequest {
  symbol: string;
  direction: "up" | "down" | "breakout" | "bounce";
  timeframe: "today" | "days" | "weeks";
  risk_budget: string;
  trigger_level?: string | null;
  target_level?: string | null;
  stop_level?: string | null;
}

export interface ProGreeksDetails {
  delta: number | null;
  gamma: number | null;
  theta: number | null;
  vega: number | null;
  iv: number | null;
  dte: number;
}

export interface PlainEnglishRiskCard {
  headline: string;
  max_loss: string;
  estimated_profit_at_target: string | null;
  breakeven: string;
  contracts: number;
  net_cost_per_contract: string;
  liquidity_status: LiquidityStatus;
  liquidity_warning: string | null;
}

export interface OptionChoiceCard {
  tier: "steady" | "balanced" | "high_leverage";
  label: string;
  strategy_summary: string;
  instrument: "option" | "option_spread";
  risk_card: PlainEnglishRiskCard;
  pro_details: ProGreeksDetails;
  suggested_draft: Draft;
}

export interface OptionIntentResponse {
  underlying_conid: number;
  underlying_symbol: string;
  underlying_sec_type: "STK" | "IND";
  spot_price: number | null;
  expiration: string | null;
  dte: number | null;
  chart_levels: Record<string, number | null>;
  expected_move: number | null;
  smaller_underlying_hint: string | null;
  choices: OptionChoiceCard[];
}

export interface MiniChainLeg {
  conid: number;
  right: "C" | "P";
  bid: number | null;
  ask: number | null;
  mid: number | null;
  last: number | null;
  spread: number | null;
  spread_pct: number | null;
  volume: number | null;
  liquidity_status: LiquidityStatus;
  liquidity_warning: string | null;
  pro_details: ProGreeksDetails;
}

export interface MiniChainStrike {
  strike: number;
  is_atm: boolean;
  call: MiniChainLeg | null;
  put: MiniChainLeg | null;
}

export interface MiniOptionChainResponse {
  underlying_conid: number;
  underlying_symbol: string;
  spot_price: number | null;
  expiration: string;
  dte: number;
  expected_move: number | null;
  strikes: MiniChainStrike[];
}

export interface WhatIfPreview {
  status: "available" | "unavailable";
  init_margin_change: string | null;
  maint_margin_change: string | null;
  equity_with_loan_change: string | null;
  commission: string | null;
  min_commission: string | null;
  max_commission: string | null;
  commission_currency: string | null;
  warning_text: string | null;
}

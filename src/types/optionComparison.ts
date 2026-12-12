import type { Draft } from "@/orbit/foundation/plans/api";

export interface OptionThesis {
  symbol: string;
  direction: "up" | "down";
  trigger: string;
  target: string;
  invalidation: string;
  max_debit: string;
  expected_move_at: string;
  min_dte: number;
  max_dte: number;
}

export interface OptionSelection {
  expiry: string;
  long_conid: number;
  long_strike: string;
  short_conid: number | null;
  short_strike: string | null;
}

export interface OptionComparisonRequest {
  thesis: OptionThesis;
  selection?: OptionSelection;
}

export interface ComparisonLeg {
  conid: number;
  strike: number;
  right: "C" | "P";
  expiry: string;
  trading_class: string | null;
  bid: number;
  ask: number;
  tick: number;
  iv: number;
  quoted_at: string;
}

export interface RankedContract {
  candidate: {
    selection: OptionSelection;
    long: ComparisonLeg;
    short: ComparisonLeg | null;
    multiplier: 100;
    expires_at: string;
    priced_at: string;
  };
  rank: number;
  debit: number;
  quoted_debit: number;
  cost: number;
  target_pnl: number;
  invalidation_pnl: number;
  reward_risk: number;
  stressed_target_pnl: number | null;
  stressed_invalidation_pnl: number | null;
  stressed_ratio: number | null;
  stressed_rank: number | null;
  payoff: { spot: number; pnl: number }[];
}

export interface OptionComparisonResult {
  symbol: string;
  underlying_conid: number | null;
  underlying_price: number | null;
  checked_at: string;
  valid_until: string | null;
  coverage: {
    eligible_expiries: string[];
    checked_expiries: string[];
    checked_contracts: OptionSelection[];
    requested_strikes: number;
    usable_legs: number;
    considered_structures: number;
    unranked_structures: number;
  };
  contracts: RankedContract[];
  reason: string | null;
  draft: Draft | null;
  assumptions: string[];
}

export interface OptionComparisonLevels {
  symbol: string;
  underlying_conid: number;
  levels: Record<string, number | null>;
}

export type OptionThesisLevels = Pick<OptionThesis, "trigger" | "target" | "invalidation">;
export type OptionTimingPreset = "fast" | "swing" | "leaps" | "custom";
export type OptionThesisFormValues = OptionThesisLevels & {
  symbol: string;
  direction: OptionThesis["direction"];
  maxDebit: string;
  moveAt: string;
  minDte: string;
  maxDte: string;
};

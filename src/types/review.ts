import type { MemoryStat } from "./agent";

export type QuickTag = "A+ setup" | "chased" | "early exit" | "widened stop" | "chop";
export const QUICK_TAGS: readonly QuickTag[] = [
  "A+ setup", "chased", "early exit", "widened stop", "chop",
];
export type MarketPosture = "healthy" | "selective" | "defensive";
export type DisciplineTag = "followed_plan" | "widened_stop" | "early_exit" | "widened_and_early" | "open";
export type TimeOfDayBucket = "premarket" | "open_drive" | "midday" | "power_hour" | "after_hours" | "unknown";

export type TradeStoryEvent = {
  id: string; at: string | null; kind: "revision" | "submission" | "order" | "fill" | "management";
  label: string; detail: string | null;
};

export type ExecutionQuality = {
  planned_entry: string | null;
  avg_entry: string | null;
  slippage_cents: string | null;
  slippage_r: string | null;
};

export type TradeExcursion = {
  mae_usd: string | null;
  mae_r: string | null;
  mfe_usd: string | null;
  mfe_r: string | null;
  source: "cached_daily_bars" | "unavailable";
};

export type TradeJournal = {
  tags: QuickTag[];
  notes: string;
  market_posture: MarketPosture | null;
  updated_at: string | null;
};

export type TradeJournalUpdate = {
  tags: QuickTag[];
  notes: string;
  market_posture: MarketPosture | null;
};

export type TradeStory = {
  plan_id: string; conid: number; symbol: string | null;
  instrument: "stock" | "option" | "option_spread";
  direction?: "long" | "short";
  playbook: string; traded_revision: number | null; status: "open" | "closed" | "unresolved";
  opened_at?: string | null;
  closed_at: string | null; planned_risk_usd: string | null; net_realized_usd: string | null;
  realized_r: string | null;
  execution_quality?: ExecutionQuality;
  excursion?: TradeExcursion;
  discipline?: DisciplineTag;
  time_of_day?: TimeOfDayBucket;
  journal?: TradeJournal;
  timeline: TradeStoryEvent[];
};

export type EquityPoint = {
  at: string;
  plan_id: string;
  symbol: string | null;
  trade_usd: string;
  cumulative_usd: string;
  trade_r: string | null;
  cumulative_r: string | null;
  drawdown_usd: string;
  drawdown_r: string | null;
};

export type SliceStat = {
  key: string;
  label: string;
  trades: number;
  wins: number;
  win_rate: string;
  average_r: string | null;
  total_r: string | null;
  net_realized_usd: string;
};

export type PerformanceSummary = {
  closed_trades: number;
  wins: number;
  losses: number;
  win_rate: string | null;
  net_realized_usd: string;
  profit_factor: string | null;
  profit_factor_status: "available" | "no_losses" | "unavailable";
  expectancy_usd: string | null;
  expectancy_r: string | null;
  max_drawdown_usd: string;
  max_drawdown_r: string | null;
  avg_slippage_cents: string | null;
  avg_slippage_r: string | null;
};

export type ReviewAnalytics = {
  summary: PerformanceSummary;
  equity_curve: EquityPoint[];
  discipline: SliceStat[];
  by_posture: SliceStat[];
  by_time_of_day: SliceStat[];
};

export type ReplayCandle = {
  time: number; open: number; high: number; low: number; close: number; volume: number;
};

export type ReplayMarker = {
  id: string;
  time: number | null;
  at: string | null;
  price: number | null;
  kind: "entry" | "stop_move" | "partial_trim" | "target" | "exit";
  label: string;
  detail: string | null;
};

export type ReplayLevel = {
  kind: "entry" | "initial_stop" | "final_stop" | "target";
  label: string;
  price: number;
};

export type TradeReplayResponse = {
  plan_id: string;
  conid: number;
  symbol: string | null;
  instrument: "stock" | "option" | "option_spread";
  direction: "long" | "short";
  timeframe: "1d";
  bars_available: boolean;
  candles: ReplayCandle[];
  markers: ReplayMarker[];
  levels: ReplayLevel[];
};

type BrokerActivity = { id: string; conid: number; symbol: string | null };
export type UnmatchedActivity = BrokerActivity & (
  { kind: "execution"; at: string | null; side: string; quantity: string; price: string; reason: string }
  | { kind: "position_change"; observed_from: string; observed_to: string; before: string;
      after: string; unexplained_delta: string }
);
export type ReviewSnapshot = {
  connected?: boolean;
  account_mode?: "paper" | "live" | "disconnected";
  trades: TradeStory[]; playbooks: MemoryStat[]; unmatched: UnmatchedActivity[];
  memory: MemoryStat[] | null; last_reconciled_at: string | null;
  analytics?: ReviewAnalytics;
};

export type ReviewExecution = Extract<UnmatchedActivity, { kind: "execution" }>;
export type ReviewPositionChange = Extract<UnmatchedActivity, { kind: "position_change" }>;
export type ReviewActivityGroup = {
  conid: number;
  symbol: string | null;
  fills: ReviewExecution[];
  changes: ReviewPositionChange[];
};
export type ReviewActivitySession = { date: string; label: string; groups: ReviewActivityGroup[] };

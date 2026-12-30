export type StockActionSignal =
  | "entry_ready"
  | "trim_strength"
  | "theme_exit"
  | "hold"
  | "wait";

export type ThemeAlertState = "normal" | "extended" | "exit";
export type ThemeSource = "curated" | "custom";
export type ThemeCoverage = "ready" | "partial" | "pending";

export interface ThemeThresholds {
  entry_max_atr: number;
  trim_min_atr: number;
  breadth_floor_pct: number;
  min_price_usd: number;
  min_avg_dollar_vol: number;
}

export interface ThemeMarketSummary {
  spy_atr50: number | null;
  healthy_themes_pct: number;
  tracked_count: number;
}

export interface ThemeSummary {
  id: string;
  name: string;
  benchmark_symbol: string | null;
  source: ThemeSource;
  category: string;
  rank: number;
  rs_score: number;
  rs_1m_pct: number | null;
  rs_3m_pct: number | null;
  rs_6m_pct: number | null;
  weeks_leading: number;
  weeks_above_sma50: number;
  breadth_pct: number | null;
  group_atr50: number | null;
  group_pct50: number | null;
  alert_state: ThemeAlertState;
  posture_note: string;
  coverage: ThemeCoverage;
  constituent_count: number;
}

export interface HeldStockSummary {
  shares: number;
  plan_id?: string | null;
  trims_logged: number;
  remaining_pct_estimate: number | null;
}

export interface StockSparkline {
  closes: number[];
  sma50: number[];
}

export interface ThemeStockRow {
  symbol: string;
  conid: number | null;
  name: string;
  rank_in_theme: number;
  price: number;
  sma50: number;
  sma50_rising: boolean;
  atr14: number;
  atr_from_sma50: number;
  pct_from_sma50: number;
  stretch_percentile_1y: number | null;
  rs_percentile: number;
  rs_new_high: boolean;
  stage2_pass: boolean;
  setup_tag: string | null;
  action_signal: StockActionSignal;
  held_summary: HeldStockSummary | null;
  sparkline: StockSparkline;
  note: string;
}

export interface EmergingCluster {
  id: string;
  label: string;
  symbols: string[];
  avg_rs_percentile: number;
  stock_count: number;
}

export interface ThemesBoardResponse {
  as_of_session: string | null;
  market_summary: ThemeMarketSummary;
  thresholds: ThemeThresholds;
  themes: ThemeSummary[];
  emerging_clusters: EmergingCluster[];
  actionable_hold_count: number;
  refreshing: boolean;
}

export interface ThemeDetailResponse {
  theme: ThemeSummary;
  stocks: ThemeStockRow[];
  missing_symbols: string[];
}

export interface ThemeHoldItem {
  symbol: string;
  conid: number | null;
  plan_id?: string | null;
  theme_id: string | null;
  theme_name: string;
  theme_rank: number | null;
  theme_weeks_leading: number;
  theme_breadth_pct: number | null;
  shares: number;
  avg_cost: number | null;
  price: number;
  sma50: number;
  atr_from_sma50: number;
  pct_from_sma50: number;
  trims_logged: number;
  action_signal: StockActionSignal;
  guidance: string;
}

export interface ThemeHoldsResponse {
  items: ThemeHoldItem[];
  thresholds: ThemeThresholds;
}

export interface CustomThemePayload {
  name: string;
  benchmark_symbol?: string | null;
  symbols: string[];
}

export interface CustomThemeRecord {
  id: string;
  name: string;
  benchmark_symbol: string | null;
  symbols: string[];
  created_at: string;
  updated_at: string;
}

export interface TrimEventPayload {
  symbol: string;
  theme_id?: string | null;
  trimmed_pct: number;
  price: number;
  atr_from_sma50?: number | null;
  note?: string;
}

export interface TrimEventRecord {
  id: number;
  symbol: string;
  theme_id: string | null;
  trimmed_pct: number;
  price: number;
  atr_from_sma50: number | null;
  note: string;
  created_at: string;
}

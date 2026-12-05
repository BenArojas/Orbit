export interface SectorExposureRow {
  sector: string;
  sector_etf: string | null;
  market_value: number;
  weight_pct: number;
  warning: boolean;
}

export interface PositionRiskRow {
  conid: number;
  symbol: string;
  sector: string;
  market_value: number;
  risk_at_stop: number | null;
  protected: boolean;
  beta_to_spy: number | null;
}

export interface CorrelationPair {
  conid: number;
  symbol: string;
  correlation_60d: number;
  shared_sessions: number;
}

export interface PortfolioRiskResponse {
  as_of: string;
  account_value: number | null;
  total_heat_dollars: number;
  total_heat_pct_nlv: number | null;
  unprotected_positions: number;
  spy_beta_weighted_dollars: number | null;
  spy_1pct_move_dollars: number | null;
  spy_1pct_summary: string;
  sector_concentration_threshold_pct: number;
  sector_warnings: SectorExposureRow[];
  sectors: SectorExposureRow[];
  positions: PositionRiskRow[];
  correlation_matrix: Record<string, Record<string, number | null>> | null;
}

export interface PlanCorrelationResponse {
  conid: number;
  symbol: string;
  threshold: number;
  has_warning: boolean;
  highest_match: CorrelationPair | null;
  matches: CorrelationPair[];
  summary: string | null;
}

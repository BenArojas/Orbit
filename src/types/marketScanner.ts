export type ScannerPresetId =
  | "top_gainers"
  | "unusual_volume"
  | "gapping_up_3pct"
  | "near_52w_highs"
  | "high_option_activity";

export type BoardState = "fresh" | "partial" | "unavailable" | "disconnected";
export type FilterState = "verified" | "filtered" | "missing" | "pending";
export type PriceState = "live" | "delayed" | "stale" | "missing";
export type EvidenceQuality = "complete" | "partial" | "missing";

export interface ScannerHygieneFilters {
  min_price: number;
  min_avg_dollar_volume: number;
  min_daily_swing_pct: number;
  max_daily_swing_pct?: number | null;
  limit: number;
}

export interface ScannerPresetMeta {
  id: ScannerPresetId;
  label: string;
  description: string;
  scan_code: string;
  location_code: string;
  instrument: string;
}

export interface ScannerRow {
  rank: number;
  conid: number;
  symbol: string;
  company_name: string | null;
  last_price: number | null;
  change_pct: number | null;
  gap_pct: number | null;
  volume: number | null;
  avg_dollar_volume: number | null;
  session_dollar_volume?: number | null;
  daily_swing_pct: number | null;
  scan_value: string | null;
  sector_etf: string | null;
  filter_state?: "verified" | "unverified";
}

export interface ScannerRunResponse {
  preset_id: ScannerPresetId;
  label: string;
  scan_code: string;
  location_code: string;
  as_of: string;
  cached: boolean;
  filtered_out_count: number;
  unverified_count?: number;
  items: ScannerRow[];
  note: string | null;
}

export interface BoardRequest {
  preset_id: ScannerPresetId;
  filters: ScannerHygieneFilters;
}

export interface BrokerCandidate {
  conid: number;
  symbol: string;
  company_name: string | null;
  provider_rank: number;
  scan_value: string | null;
}

export interface BoardSnapshot {
  connection_id: string | null;
  snapshot_id: string | null;
  preset_id: ScannerPresetId;
  source_as_of: string | null;
  served_at: string;
  cached: boolean;
  state: BoardState;
  note: string | null;
  rows: BrokerCandidate[];
}

export interface CompactBar {
  session: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number | null;
}

export interface EvidenceRequest {
  connection_id: string;
  snapshot_id?: string | null;
  conids: number[];
}

export interface RowError {
  conid: number;
  code: string;
  retry_after_ms?: number | null;
}

export interface Evidence {
  conid: number;
  symbol: string;
  sector_etf: string | null;
  sector_source: string | null;
  sector_mapping_status?: "mapped" | "override" | "etf" | "unknown" | null;
  rs_percentile: number | null;
  analysis: import("@/orbit/foundation/ideas/api").Analysis;
  daily_as_of: string | null;
  intraday_as_of: string | null;
  valid_until: string | null;
  avg_dollar_volume_20d: number | null;
  range_pct: number | null;
  session_dollar_volume: number | null;
  filter_state: FilterState;
  filter_reasons: string[];
  chart: CompactBar[];
  quality: EvidenceQuality;
  missing: string[];
  evidence_ref?: string | null;
}

export interface EvidenceBatch {
  connection_id: string;
  snapshot_id: string | null;
  checked_at: string;
  session_date: string | null;
  posture: string | null;
  rules_revision: string;
  leader_revision: string | null;
  items: Evidence[];
  errors: RowError[];
}

export interface PriceObservation {
  conid: number;
  last: number | null;
  prior_close: number | null;
  high: number | null;
  low: number | null;
  volume: number | null;
  received_at: string | null;
  valid_until: string | null;
  market_data_type: string;
  state: PriceState;
}

export interface PriceBatch {
  connection_id: string | null;
  served_at: string;
  items: PriceObservation[];
}

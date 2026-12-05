export type ScannerPresetId =
  | "top_gainers"
  | "unusual_volume"
  | "gapping_up_3pct"
  | "near_52w_highs"
  | "high_option_activity";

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
  daily_swing_pct: number | null;
  scan_value: string | null;
  sector_etf: string | null;
}

export interface ScannerRunResponse {
  preset_id: ScannerPresetId;
  label: string;
  scan_code: string;
  location_code: string;
  as_of: string;
  cached: boolean;
  filtered_out_count: number;
  items: ScannerRow[];
  note: string | null;
}

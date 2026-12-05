export type CatalystStatus = "available" | "none_scheduled" | "unavailable";
export type CatalystSource = "ibkr_wsh" | "ibkr_news" | "calendar_cache" | "unavailable";

export interface CatalystSnapshot {
  conid: number;
  symbol: string;
  earnings_date: string | null;
  days_to_earnings: number | null;
  earnings_status: CatalystStatus;
  ex_dividend_date: string | null;
  days_to_dividend: number | null;
  dividend_status: CatalystStatus;
  recent_news_count_24h: number | null;
  latest_headline: string | null;
  has_orb_catalyst: boolean | null;
  source: CatalystSource;
  as_of: string;
  note: string | null;
}

export interface CatalystBatchResponse {
  items: Record<string, CatalystSnapshot>;
}

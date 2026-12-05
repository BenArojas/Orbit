import type { OptionLiveReprice } from "./scenarios";

export interface WatchStatus {
  revision: number;
  status: "unavailable" | "past_limit" | "at_entry" | "near" | "waiting";
  distance: string | null;
  reference: string;
  near_threshold: string;
  checked_at: string;
  market_data_type: string;
  regular_hours: boolean;
  quote: { freshness: string; received_at: string | null; age_seconds: number | null };
  option_live?: OptionLiveReprice;
}

export interface WatchUpdate {
  snapshot: WatchStatus;
  timing?: { sequence: number; callback_ms: number };
}

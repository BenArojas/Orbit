import type { CoachingCheck, DebriefMetrics, ProviderSelection } from "./agent";

export type SessionBriefPhase = "pre_market" | "close";

export interface SessionBriefRequest {
  phase: SessionBriefPhase;
  date?: string;
  include_ai?: boolean;
  connection?: ProviderSelection;
}

export interface PreMarketMetrics {
  session_date: string;
  posture: "healthy" | "selective" | "defensive" | null;
  leading_sectors: string[];
  lagging_sectors: string[];
  overnight_open_plans: number;
  watching_plans: number;
  active_alerts: number;
  earnings_within_5d: string[];
  top_matched_symbols: string[];
}

export interface SessionBriefResponse {
  phase: SessionBriefPhase;
  status: "answered" | "local_only" | "unavailable";
  pre_market: PreMarketMetrics | null;
  debrief: DebriefMetrics | null;
  content: string;
  checks: CoachingCheck[];
  shared_positions: boolean;
  used_memory: boolean;
}

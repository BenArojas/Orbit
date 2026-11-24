import type { Draft, Plan, Size } from "@/orbit/foundation/plans/api";

export type ProviderId = "openai" | "openrouter" | "vercel";
export type ProviderSelection = { provider: ProviderId; model: string | null; custom_images: boolean; custom_tools: boolean };
export type CredentialStatus = "configured" | "missing" | "unavailable";
export type AgentSettings = { share_positions: boolean; memory_level: 0 | 1; connection: ProviderSelection };
export type MemoryStat = { playbook: string; trades: number; wins: number; win_rate: string; average_r: string };
export type AgentStatus = {
  settings: AgentSettings; credential: CredentialStatus; credentials: Record<ProviderId, CredentialStatus>;
  supports_images: boolean; supports_tools: boolean;
  memory: MemoryStat[] | null; cli_available: false;
};
export type AgentReply = { status: "answered" | "blocked" | "unavailable"; content: string };
export type Choice = "keep_plan" | "stop_to_entry" | "exit_now" | "cancel_remainder";
export type CheckIn = {
  id: string; plan_id: string; symbol: string; kind: "fill" | "target" | "near_stop" | "volume" | "checkpoint";
  use_live_fork: boolean;
  occurred_at: string; expires_at: string; choices: Choice[];
};
export type ThesisInput = { symbol: string; horizon: "intraday" | "swing"; risk_budget: string };
export type Screenshot = { mime: "image/png" | "image/jpeg"; image: string };
export type ScreenshotCheck = {
  status: "fresh" | "stale" | "mismatch" | "unverified" | "unavailable"; message: string; candle_at: string | null;
};
export type ThesisProposal = {
  proposal_id: string | null;
  market: { symbol: string; quote: { bid: number | null; ask: number | null; market_data_type: string; entry_data_eligible: boolean };
    typical_move: string | null; premarket_range: null; max_risk: string; daily_loss_limit: string };
  alternatives: { name: "Intraday" | "Swing" | "Options"; draft: Draft | null; sizing: Size | null;
    contract: string | null; reason: string | null }[];
};
export type SavedThesis = { items: Plan[] };

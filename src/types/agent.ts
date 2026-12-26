import type { Draft, Plan, Size } from "@/orbit/foundation/plans/api";
import type { ReviewSnapshot } from "./agentReview";

export type ProviderId = "openai" | "openrouter" | "vercel";
export type MemoryLevel = 0 | 1 | 2;
export type ProviderSelection = { provider: ProviderId; model: string | null; custom_images: boolean; custom_tools: boolean };
export type AgentModelOption = {
  id: string;
  label: string;
  compatibility?: "compatible" | "incompatible" | "unknown";
  reason?: string | null;
  retirement_date?: string | null;
};
export type AgentModelCatalog = { provider: ProviderId; items: AgentModelOption[] };
export type AgentModelChoice = { kind: "default" } | { kind: "suggestion"; id: string } | { kind: "custom" };
export type ModelPolicy = {
  openai_retirements: Record<string, string>;
  non_chat_prefixes: string[];
};
export type ModelReadinessState = "available" | "retiring" | "unavailable" | "unknown";
export type ModelReadiness = {
  effective_model: string;
  state: ModelReadinessState;
  retirement_date: string | null;
  replacement_candidate: string | null;
};
export type CredentialStatus = "configured" | "missing" | "unavailable";
export type AgentSettings = { share_positions: boolean; memory_level: MemoryLevel; connection: ProviderSelection };
export type MemoryStat = { playbook: string; trades: number; wins: number; win_rate: string; average_r: string };
export type PostureEdgeStat = {
  playbook: string;
  posture: "healthy" | "selective" | "defensive" | "unknown";
  trades: number;
  win_rate: string;
  average_r: string;
};
export type SessionGuardrailStat = {
  closed_today: number;
  consecutive_losses_today: number;
  net_realized_r_today: string | null;
  opening_30m_average_r: string | null;
  midday_average_r: string | null;
};
export type BehavioralMemoryPreview = {
  posture_edges: PostureEdgeStat[];
  session_guardrails: SessionGuardrailStat;
};
export type AgentStatus = {
  settings: AgentSettings; credential: CredentialStatus; credentials: Record<ProviderId, CredentialStatus>;
  supports_images: boolean; supports_tools: boolean;
  memory: MemoryStat[] | null;
  behavioral_memory?: BehavioralMemoryPreview | null;
  cli_available: false;
  readiness?: ModelReadiness | null;
  model_policy?: ModelPolicy | null;
  comparison_challenge_available?: boolean;
};
export type AgentWorkspace = { symbol: string };
export type AgentReply = {
  action?: import("./agentActions").WorkspaceAction | null;
  history_receipt?: string;
  review?: ReviewSnapshot;
  thread_id?: string | null;
  interrupt_id?: string | null;
  status: "answered" | "blocked" | "unavailable" | "awaiting_confirmation";
  content: string;
};
export type AgentStreamChunk = {
  type: "delta" | "progress" | "card" | "done" | "error";
  id?: string;
  delta?: string;
  progress?: import("./agentInlineCards").AgentStreamProgress;
  card?: import("./agentInlineCards").AgentInlineCard;
  reply?: AgentReply;
  message?: string;
};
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

export type CoachingCheck = {
  severity: "info" | "warn" | "risk";
  category: "history" | "earnings" | "concentration" | "discipline" | "slippage" | "unmatched" | "overnight";
  title: string;
  detail: string;
};

export type CritiqueRequest = {
  plan_id?: string;
  scenario_tree_id?: string;
  connection?: ProviderSelection;
};

export type CritiqueResponse = {
  status: "answered" | "local_only" | "unavailable";
  target_label: string;
  content: string;
  checks: CoachingCheck[];
  shared_positions: boolean;
  used_memory: boolean;
};

export type DebriefRequest = {
  date?: string;
  include_ai?: boolean;
  connection?: ProviderSelection;
};

export type DebriefMetrics = {
  session_date: string;
  closed_trades: number;
  open_trades: number;
  net_realized_usd: string;
  average_r: string | null;
  avg_slippage_cents: string | null;
  followed_plan_count: number;
  deviated_count: number;
  unmatched_count: number;
  overnight_open_plans: number;
  overnight_holdings_shared: number | null;
};

export type DebriefResponse = {
  status: "answered" | "local_only" | "unavailable";
  metrics: DebriefMetrics;
  content: string;
  checks: CoachingCheck[];
  shared_positions: boolean;
  used_memory: boolean;
};

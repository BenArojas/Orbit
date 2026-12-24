import type { WorkspaceCommands } from "./agentActions";
import type { CritiqueResponse } from "./agent";
import type { ChartTimeframe } from "./chartTimeframe";
import type { DiscoverySourceFilter } from "./ideasDiscovery";
import type { PlaybookId } from "@/orbit/foundation/ideas/api";

export type SetupReviewSelection = {
  kind: "setup" | "chart";
  conid: number;
  timeframe?: ChartTimeframe;
  connection_id?: string | null;
  chart_ref?: string;
  include_extended?: boolean;
  selected_ref?: string | null;
  peer_refs?: string[];
  sector_ref?: string | null;
  snapshot_id?: string | null;
  source?: DiscoverySourceFilter;
  playbook_id?: PlaybookId | null;
};

export type ReviewSelection = (
  | SetupReviewSelection
  | { kind: "plan"; plan_id: string; revision: number }
  | { kind: "scenario"; scenario_tree_id: string; revisions: Record<string, number>; updated_at: string }
) & { version?: "review.v1" };

export interface ReviewFinding {
  code: string;
  title: string;
  detail: string;
  evidence: string[];
  recheck: string;
  severity: "info" | "warning" | "risk";
  field: string | null;
  node_id: string | null;
}

export type AgentAlertProposal = {
  conid: number;
  price: number;
  direction: "crosses_above" | "crosses_below";
};

export type AgentDraftProposal = {
  conid: number;
  symbol: string;
  playbook_id?: PlaybookId | null;
  anchor_level?: number | null;
};

export interface ReviewSnapshot {
  alert_proposal?: AgentAlertProposal | null;
  draft_proposal?: AgentDraftProposal | null;
  status: "ready" | "insufficient" | "changed" | "unavailable";
  label: string;
  findings: ReviewFinding[];
  observed_at: string | null;
  valid_until: string | null;
  review_id: string | null;
}

export type ReviewResponse = CritiqueResponse & { review?: ReviewSnapshot };

export type WorkspaceReview = {
  label: string;
  evidenceKey?: string;
  observedAt?: string | null;
  automatic?: number;
} & ({ selection: ReviewSelection } | { findings: ReviewFinding[] });

export type RegisteredReview = WorkspaceReview & { id: string; identity: string; commands?: WorkspaceCommands };

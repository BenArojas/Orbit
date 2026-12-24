import type { Draft, Size } from "@/orbit/foundation/plans/api";
import type { PlaybookId } from "@/orbit/foundation/ideas/api";
import type { ProviderSelection } from "./agent";

export interface ThesisParseRequest {
  notes: string;
  default_risk_budget?: string;
  connection?: ProviderSelection;
}

export interface ParsedThesis {
  status: "parsed" | "local_fallback";
  symbol: string | null;
  horizon: "intraday" | "swing" | null;
  risk_budget: string | null;
  entry_idea: string | null;
  invalidation_idea: string | null;
  missing_pieces: string[];
  warnings: string[];
}

export interface SetupDraftRequest {
  conid: number;
  playbook_id?: PlaybookId | null;
  risk_budget?: string;
}

export interface SetupDraftResponse {
  symbol: string;
  conid: number;
  draft: Draft;
  sizing: Size;
}

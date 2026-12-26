export type InlineCardStatus = "available" | "partial" | "unavailable";
export type InlineProgressState = "running" | "done";
export type InlineToolName = "market_quote" | "ticker_technicals" | "playbook_evaluation";

export interface AgentStreamProgress {
  id: string;
  tool: InlineToolName;
  symbol: string;
  label: string;
  state: InlineProgressState;
}

export interface MarketQuoteCard {
  kind: "market_quote";
  id: string;
  symbol: string;
  status: InlineCardStatus;
  bid?: number | null;
  ask?: number | null;
  market_data_type?: string | null;
  entry_data_eligible: boolean;
  freshness?: string | null;
}

export interface TickerTechnicalsCard {
  kind: "ticker_technicals";
  id: string;
  symbol: string;
  status: InlineCardStatus;
  daily_as_of?: string | null;
  last_close?: number | null;
  sma_20?: number | null;
  sma_50?: number | null;
  sma_200?: number | null;
  adr_20d_pct?: number | null;
  sector_etf?: string | null;
  rs_percentile?: number | null;
  market_posture?: string | null;
  earnings_days?: number | null;
}

export interface PlaybookRuleCheck {
  rule: string;
  observed?: string | number | boolean | null;
  required?: string | number | boolean | null;
  passed?: boolean | null;
}

export interface PlaybookCardItem {
  id: string;
  match?: boolean | null;
  near_miss: boolean;
  rules: PlaybookRuleCheck[];
}

export interface PlaybookEvaluationCard {
  kind: "playbook_evaluation";
  id: string;
  symbol: string;
  status: InlineCardStatus;
  daily_as_of?: string | null;
  market_posture?: string | null;
  rs_percentile?: number | null;
  playbooks: PlaybookCardItem[];
}

export type AgentInlineCard =
  | MarketQuoteCard
  | TickerTechnicalsCard
  | PlaybookEvaluationCard;

export type InlineCardStatus = "available" | "partial" | "unavailable";
export type InlineProgressState = "running" | "done";
export type InlineToolName =
  | "market_quote"
  | "ticker_technicals"
  | "playbook_evaluation"
  | "propose_price_alert"
  | "propose_plan_draft";

export type HitlCardState =
  | "pending_confirm"
  | "submitting"
  | "confirmed"
  | "cancelled"
  | "unavailable";

export type AlertDirection = "crosses_above" | "crosses_below";
export type DraftHorizon = "intraday" | "swing";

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

export interface HitlAlertCard {
  kind: "hitl_alert";
  id: string;
  thread_id: string;
  interrupt_id?: string | null;
  state: HitlCardState;
  symbol: string;
  conid?: number | null;
  name: string;
  price?: number | null;
  direction: AlertDirection;
  saved_rule_id?: number | null;
  error_message?: string | null;
}

export interface HitlDraftCard {
  kind: "hitl_draft";
  id: string;
  thread_id: string;
  interrupt_id?: string | null;
  state: HitlCardState;
  symbol: string;
  conid?: number | null;
  horizon: DraftHorizon;
  playbook?: string | null;
  risk_budget?: string | null;
  trigger?: string | null;
  entry?: string | null;
  stop?: string | null;
  targets: string[];
  quantity?: number | null;
  planned_risk?: string | null;
  max_risk?: string | null;
  saved_plan_id?: string | null;
  error_message?: string | null;
}

export interface HitlAlertEdits {
  name?: string;
  price?: number;
  direction?: AlertDirection;
}

export interface HitlDraftEdits {
  horizon?: DraftHorizon;
  risk_budget?: string;
  trigger?: string;
  entry?: string;
  stop?: string;
  targets?: string[];
}

export interface HitlResolutionInput {
  cardId: string;
  thread_id: string;
  interrupt_id: string;
  decision: "confirm" | "cancel";
  alert_edits?: HitlAlertEdits;
  draft_edits?: HitlDraftEdits;
}

export type AgentInlineCard =
  | MarketQuoteCard
  | TickerTechnicalsCard
  | PlaybookEvaluationCard
  | HitlAlertCard
  | HitlDraftCard;

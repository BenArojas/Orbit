export type InlineCardStatus = "available" | "partial" | "unavailable";
export type InlineProgressState = "running" | "done";
export type InlineToolName =
  | "market_quote"
  | "ticker_technicals"
  | "playbook_evaluation"
  | "propose_price_alert"
  | "propose_plan_draft"
  | "start_thesis_builder"
  | "search_trading_memory"
  | "analyze_review_sql"
  | "run_specialist_investigation";

export type SpecialistId = "playbooks" | "catalysts" | "portfolio_risk" | "memory";
export type SpecialistSeverity = "clear" | "info" | "warn" | "risk" | "private" | "unavailable";
export type SpecialistVerdict = "clear" | "caution" | "high_risk" | "partial";

export type RagSourceKind = "trade" | "debrief" | "playbook";
export type RagVectorBackend = "sqlite_vec" | "polars_blob" | "fts_only";
export type AnalyticsViewKind = "table" | "bar" | "line";
export type AnalyticsColumnFormat = "text" | "number" | "r_multiple" | "percent" | "usd" | "date";
export type AnalyticsCellValue = string | number | boolean | null;

export type HitlCardState =
  | "pending_confirm"
  | "submitting"
  | "confirmed"
  | "cancelled"
  | "unavailable";

export type ThesisBuilderState =
  | "needs_input"
  | "select_alternatives"
  | "submitting"
  | "confirmed"
  | "cancelled"
  | "unavailable";

export type AlertDirection = "crosses_above" | "crosses_below";
export type DraftHorizon = "intraday" | "swing";
export type ThesisAlternativeName = "Intraday" | "Swing" | "Options";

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

export interface ThesisMarketSummary {
  bid?: number | null;
  ask?: number | null;
  market_data_type?: string | null;
  entry_data_eligible: boolean;
  typical_move?: string | null;
  max_risk?: string | null;
  daily_loss_limit?: string | null;
}

export interface ThesisAlternativeSummary {
  name: ThesisAlternativeName;
  available: boolean;
  instrument?: "stock" | "option" | null;
  contract?: string | null;
  quantity?: number | null;
  entry?: string | null;
  trigger?: string | null;
  stop?: string | null;
  targets: string[];
  planned_risk?: string | null;
  reason?: string | null;
}

export interface ThesisBuilderCard {
  kind: "thesis_builder";
  id: string;
  thread_id: string;
  interrupt_id?: string | null;
  state: ThesisBuilderState;
  notes: string;
  symbol?: string | null;
  horizon?: DraftHorizon | null;
  risk_budget?: string | null;
  entry_idea?: string | null;
  invalidation_idea?: string | null;
  missing_pieces: string[];
  warnings: string[];
  market?: ThesisMarketSummary | null;
  alternatives: ThesisAlternativeSummary[];
  saved_plan_ids: string[];
  saved_names: ThesisAlternativeName[];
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

export interface ThesisResumeEdits {
  action: "submit_inputs" | "revise_inputs" | "confirm_selection";
  symbol?: string;
  horizon?: DraftHorizon;
  risk_budget?: string;
  selected_alternatives?: ThesisAlternativeName[];
}

export interface HitlResolutionInput {
  cardId: string;
  thread_id: string;
  interrupt_id: string;
  decision: "confirm" | "cancel";
  graph_kind?: "hitl" | "thesis";
  fallback_state?: HitlCardState | ThesisBuilderState;
  alert_edits?: HitlAlertEdits;
  draft_edits?: HitlDraftEdits;
  thesis_edits?: ThesisResumeEdits;
}

export interface RagCitationTarget {
  kind: RagSourceKind;
  source_id: string;
  symbol?: string | null;
  session_date?: string | null;
  playbook_id?: string | null;
}

export interface RagCitationItem {
  ref: number;
  chunk_id: string;
  source_kind: RagSourceKind;
  title: string;
  symbol?: string | null;
  as_of?: string | null;
  excerpt: string;
  relevance: "high" | "medium";
  target: RagCitationTarget;
}

export interface RagCitationsCard {
  kind: "rag_citations";
  id: string;
  query: string;
  status: InlineCardStatus;
  backend: RagVectorBackend;
  citations: RagCitationItem[];
  note?: string | null;
}

export interface AnalyticsColumn {
  key: string;
  label: string;
  format: AnalyticsColumnFormat;
}

export interface AnalyticsChartSpec {
  kind: "bar" | "line";
  x_key: string;
  y_key: string;
  y_label: string;
  y_format: AnalyticsColumnFormat;
}

export interface ReviewAnalyticsCard {
  kind: "review_analytics";
  id: string;
  title: string;
  question: string;
  status: InlineCardStatus;
  view: AnalyticsViewKind;
  sql?: string | null;
  columns: AnalyticsColumn[];
  rows: Record<string, AnalyticsCellValue>[];
  chart?: AnalyticsChartSpec | null;
  row_count: number;
  truncated: boolean;
  note?: string | null;
}

export interface SpecialistSection {
  specialist: SpecialistId;
  label: string;
  severity: SpecialistSeverity;
  headline: string;
  details: string[];
  privacy_gated: boolean;
}

export interface SpecialistInvestigationCard {
  kind: "specialist_investigation";
  id: string;
  symbol: string;
  playbook_id?: string | null;
  status: InlineCardStatus;
  verdict: SpecialistVerdict;
  summary: string;
  sections: SpecialistSection[];
  citations: RagCitationItem[];
  shared_positions: boolean;
  used_memory: boolean;
  as_of?: string | null;
}

export type AgentInlineCard =
  | MarketQuoteCard
  | TickerTechnicalsCard
  | PlaybookEvaluationCard
  | HitlAlertCard
  | HitlDraftCard
  | ThesisBuilderCard
  | RagCitationsCard
  | ReviewAnalyticsCard
  | SpecialistInvestigationCard;

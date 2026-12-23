/** Shared sidecar data reads and writes used by the Orbit foundation. */
import { sidecarRequest } from "@/lib/sidecarClient";

export interface ConidResponse {
  conid: number;
  symbol: string;
  /** Company name — populated when IBKR search finds it (may be empty string) */
  companyName?: string;
}

export interface RSLeader {
  conid: number | null;
  symbol: string;
  company_name?: string | null;
  sector: string | null;
  raw_strength: number | null;
  published_percentile: number | null;
  source_price: number | null;
  avg_volume_50: number | null;
  source_rank: number;
}

export interface RSLeadersResponse {
  coverage?: "top_30_only";
  coverage_limit?: number;
  status: "available" | "stale" | "unavailable" | "verifying";
  source_name?: string;
  source_kind?: "published" | "custom_url" | "manual_csv" | "computed";
  source_revision: string | null;
  source_published_at: string | null;
  fetched_at: string | null;
  checked_at?: string | null;
  evidence_session: string | null;
  freshness: "stale" | "unknown";
  eligible_count: number;
  items: RSLeader[];
  issues: string[];
}

export interface MarketExtendedQuote {
    session: "pre_market" | "after_hours";
    price: number;
    timestamp: number;
    change: number | null;
    change_percent: number | null;
}

export interface MarketInstrumentEvidence {
    symbol: string;
    name: string | null;
    conid: number | null;
    session_date: string | null;
    close: number | null;
    previous_close?: number | null;
    ema21: number | null;
    sma50: number | null;
    ema21_distance_pct: number | null;
    sma50_distance_pct: number | null;
    sma200: number | null;
    trend: "constructive" | "weak" | "mixed" | null;
    above_sma50: boolean | null;
    unavailable_reason: string | null;
    extended?: MarketExtendedQuote | null;
}

export interface MarketAssessmentResponse {
    status: "complete" | "partial" | "incomplete";
    posture: "healthy" | "selective" | "defensive" | null;
    expected_session: string | null;
    evidence_session: string | null;
    calculated_at: string;
    indices: MarketInstrumentEvidence[];
    sectors: MarketInstrumentEvidence[];
    participation: {
        total: 11;
        available: number;
        missing: number;
        confirmed_above: number;
        possible_above_min: number;
        possible_above_max: number;
    };
    issues: string[];
    previous_assessment: {
        posture: "healthy" | "selective" | "defensive";
        evidence_session: string;
        calculated_at: string;
    } | null;
    next_reconcile_at: string | null;
    market_open: boolean;
}

export interface CandleData {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export type DrawingKind =
    | "horizontal_line"
    | "trend_line"
    | "ray"
    | "rectangle"
    | "vertical_line"
    | "text"
    | "long_position"
    | "short_position"
    | "forecast"
    | "bars_pattern";

/** A single anchor point — position in time + price space. */
export interface DrawingAnchor {
    time: number;   // Unix seconds
    price: number;
}

/** Visual style for a drawing (all fields optional). */
export interface DrawingStylePayload {
    line_color?: string;    // Hex e.g. "#2962FF"
    line_width?: number;    // 1..4
    line_style?: "solid" | "dashed" | "dotted";
    fill_color?: string;
    text?: string;
}

/** A persisted drawing returned from the server. */
export interface Drawing {
    id: number;
    conid: number;
    kind: DrawingKind;
    anchors: DrawingAnchor[];
    style?: DrawingStylePayload | null;
    created_at: string;
    updated_at?: string | null;
}

/** POST /drawings request body. */
export interface CreateDrawingRequest {
    conid: number;
    kind: DrawingKind;
    anchors: DrawingAnchor[];
    style?: DrawingStylePayload;
}

/** PUT /drawings/{id} request body — partial update. */
export interface UpdateDrawingRequest {
    anchors?: DrawingAnchor[];
    style?: DrawingStylePayload;
}
// ── Sectors / pulse dashboard ───────────────────────────────

export interface WatchlistInfo {
    id: string;
    name: string;
}


export type NewsCandleMethod =
    | "volume_spike"
    | "range_spike"
    | "gap"
    | "long_wick";

export type TriggerCondition = {
    indicator: string;
    condition: "above" | "below" | "crosses_above" | "crosses_below" | "fires";
    threshold: number | null;
    news_candle_method?: "volume_spike" | "range_spike" | "gap" | "long_wick" | null;
};

export type TriggerRule = {
    id: number;
    name: string;
    enabled: boolean;
    timeframe: string;
    scan_interval_seconds: number;
    watchlist_name: string | null;
    conid: number | null;
    symbol: string | null;
    template_id: number | null;
    ibkr_mirror_target: string | null;
    revision: number;
    conditions: TriggerCondition[];
    created_at: string;
    updated_at: string;
};

export type TriggerRuleCreate = Omit<TriggerRule, "id" | "revision" | "created_at" | "updated_at">;

export type TriggerRuleUpdate = Partial<TriggerRuleCreate>;

export type TriggerConditionValue = {
    indicator: string;
    condition: string;
    threshold: number | null;
    actual_value: number | null;
    news_candle_method?: string | null;
    condition_role?: "waiting" | "invalidation" | null;
};

export type TriggerHit = {
    id: number;
    rule_id: number;
    rule_revision?: number | null;
    rule_evaluation_id?: number | null;
    rule_name: string | null;
    conid: number;
    symbol: string;
    triggered_at: string;
    watchlist_name: string | null;
    condition_values: TriggerConditionValue[];
    dismissed_at: string | null;
    snoozed_until: string | null;
    source_watchlist: string | null;
    target_watchlist: string | null;
    moved_back: boolean;
    expires_at: string | null;
};

export const parallaxApi = {
    refreshRSLeaders: (signal?: AbortSignal, automatic = false) =>
        sidecarRequest<RSLeadersResponse>("POST", automatic ? "/rs/leaders/refresh?automatic=true" : "/rs/leaders/refresh", undefined, signal),

    importRSLeaders: (csvText: string, sourceLabel = "Manual CSV", signal?: AbortSignal) =>
        sidecarRequest<RSLeadersResponse>("POST", "/rs/leaders/import", { csv_text: csvText, source_label: sourceLabel }, signal),

    computeLocalRSLeaders: (signal?: AbortSignal) =>
        sidecarRequest<RSLeadersResponse>("POST", "/rs/leaders/compute", undefined, signal),

    marketAssessment: (signal?: AbortSignal) =>
        sidecarRequest<MarketAssessmentResponse>("GET", "/market/assessment", undefined, signal),

    resolveConid: (symbol: string, secType?: string, signal?: AbortSignal) => {
        const qs = secType ? `?sec_type=${encodeURIComponent(secType)}` : "";
        return sidecarRequest<ConidResponse>(
            "GET",
            `/market/conid/${encodeURIComponent(symbol)}${qs}`,
            undefined,
            signal,
        );
    },

    deleteWatchlist: (watchlistId: string) =>
        sidecarRequest<void>("DELETE", `/watchlist/lists/${encodeURIComponent(watchlistId)}`),

    watchlistAddInstrument: (watchlistId: string, conid: number, signal?: AbortSignal) =>
        sidecarRequest<{ added: boolean; conid: number }>(
            "POST",
            `/watchlist/${encodeURIComponent(watchlistId)}/instruments`,
            { conid },
            signal,
        ),

    watchlistRemoveInstrument: (watchlistId: string, conid: number, signal?: AbortSignal) =>
        sidecarRequest<{ removed: boolean; conid: number }>(
            "DELETE",
            `/watchlist/${encodeURIComponent(watchlistId)}/instruments/${conid}`,
            undefined,
            signal,
        ),

    getTriggerRules: () =>
        sidecarRequest<TriggerRule[]>("GET", "/triggers/rules"),

    createTriggerRule: (rule: TriggerRuleCreate) =>
        sidecarRequest<TriggerRule>("POST", "/triggers/rules", rule),

    updateTriggerRule: (id: number, patch: TriggerRuleUpdate) =>
        sidecarRequest<TriggerRule>("PATCH", `/triggers/rules/${id}`, patch),

    getTriggerHits: (
        opts: {
            limit?: number;
            status?: "active" | "dismissed" | "snoozed" | "all";
            watchlist?: string;
        } = {},
    ) => {
        const params = new URLSearchParams();
        if (opts.limit != null) params.set("limit", String(opts.limit));
        if (opts.status) params.set("status", opts.status);
        if (opts.watchlist) params.set("watchlist", opts.watchlist);
        const q = params.toString();
        return sidecarRequest<TriggerHit[]>("GET", `/triggers/hits${q ? `?${q}` : ""}`);
    },

    dismissTriggerHit: (id: number) =>
        sidecarRequest<void>("POST", `/triggers/hits/${id}/dismiss`),

    createDrawing: (req: CreateDrawingRequest) =>
        sidecarRequest<Drawing>("POST", "/drawings", req),

    updateDrawing: (id: number, req: UpdateDrawingRequest) =>
        sidecarRequest<Drawing>("PUT", `/drawings/${id}`, req),

    deleteDrawing: (id: number) =>
        sidecarRequest<{ deleted: boolean; id: number }>("DELETE", `/drawings/${id}`),

    getDrawings: (conid: number) =>
        sidecarRequest<Drawing[]>("GET", `/drawings/${conid}`),
};

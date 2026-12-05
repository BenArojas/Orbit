"""
Pydantic models for all request/response types in the Orbit sidecar API.

Most contracts currently serve the Parallax module; MoonMarket
should add their contracts here as they join the shared sidecar.

These models are "contracts" — they define the exact shape of data
flowing between frontend and backend. If data doesn't match the
contract, it gets rejected immediately instead of causing bugs later.

Organized by domain:
  - Health / Auth  — app status and IBKR session
  - Market Data    — quotes, candles, search results
  - Trigger Rules  — alert conditions (e.g., "RSI below 30")
  - Trigger Hits   — log of fired alerts
  - Settings       — app preferences
  - Indicators     — technical indicator computation requests/responses

Note: Watchlists are managed in IBKR — no local models needed.
"""

from __future__ import annotations

import math

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from typing import Annotated, Any, Literal, Optional
from constants.ibkr_history import Timeframe


# ═══════════════════════════════════════════════════════════════
#  Health / Auth
# ═══════════════════════════════════════════════════════════════


class HealthResponse(BaseModel):
    """Response from GET /health — is the backend alive and connected?"""
    status: str                  # "ok" or "degraded"
    ibkr_connected: bool         # Can we reach the IBKR gateway?
    ibkr_authenticated: bool     # Is the session logged in?
    ws_ready: bool               # Is the WebSocket streaming data?
    version: str                 # App version (e.g., "0.1.0")


class QuoteResponse(BaseModel):
    """
    A full market data snapshot for one stock.
    This is what you see on a typical stock ticker:
    price, bid/ask, high/low, volume, etc.
    """
    conid: int                                   # IBKR's unique ID for this security
    symbol: str = ""                             # Ticker symbol (AAPL, SPY, etc.)
    companyName: str = ""                        # Full company name
    lastPrice: Optional[float] = None            # Most recent trade price
    bid: Optional[float] = None                  # Highest price someone will pay right now
    ask: Optional[float] = None                  # Lowest price someone will sell for right now
    bidSize: Optional[float] = None              # Shares/contracts bid at the best bid
    askSize: Optional[float] = None              # Shares/contracts offered at the best ask
    open: Optional[float] = None                 # Price at market open today
    high: Optional[float] = None                 # Highest price today
    low: Optional[float] = None                  # Lowest price today
    previousClose: Optional[float] = None        # Yesterday's closing price
    changePercent: Optional[float] = None        # % change from yesterday
    changeAmount: Optional[float] = None         # $ change from yesterday
    volume: Optional[float] = None               # Number of shares traded today


class CandleData(BaseModel):
    """
    One candle (bar) on a chart.

    A "candle" represents price action over a time period (1 minute, 1 day, etc.).
    - open: price at the start of the period
    - high: highest price during the period
    - low: lowest price during the period
    - close: price at the end of the period
    - volume: how many shares were traded

    The "time" is a Unix timestamp (seconds since January 1, 1970).
    TradingView Lightweight Charts expects this format.
    """
    time: int                   # Unix timestamp in seconds
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


class SearchResult(BaseModel):
    """One result from a symbol search (GET /market/search)."""
    conid: Optional[int] = None
    symbol: Optional[str] = None
    companyName: str = ""
    secType: str = ""            # Security type: STK, ETF, OPT, etc.


class ConidResponse(BaseModel):
    """Response from GET /market/conid/{symbol} — resolves ticker to IBKR ID."""
    conid: int
    symbol: str


# ═══════════════════════════════════════════════════════════════
#  Instruments Cache
#
#  Orbit integration: This is the shared instrument lookup table.
#  Parallax writes to it (via market search/conid resolution).
#  MoonMarket reads from it to resolve conid → symbol.
# ═══════════════════════════════════════════════════════════════


class InstrumentResponse(BaseModel):
    """
    A cached instrument from the local instruments table.
    conid is the universal key across the entire Orbit.
    """
    conid: int                   # IBKR's unique contract ID — the universal key
    symbol: str                  # Ticker (AAPL, SPY, QQQ)
    company_name: str = ""       # Full company name
    sec_type: str = "STK"        # STK, ETF, OPT, FUT, etc.
    cached_at: str = ""          # When this was last refreshed from IBKR


# ═══════════════════════════════════════════════════════════════
#  MoonMarket Portfolio
# ═══════════════════════════════════════════════════════════════


class TriggerConditionPayload(BaseModel):
    """A single condition inside a multi-condition rule."""
    indicator: str
    condition: Literal["above", "below", "crosses_above", "crosses_below", "fires"]
    threshold: Optional[float] = None
    news_candle_method: Optional[Literal["volume_spike", "range_spike", "gap", "long_wick"]] = None

    @model_validator(mode="after")
    def _validate_news_candle(self) -> "TriggerConditionPayload":
        if self.indicator == "news_candle":
            if self.news_candle_method is None:
                raise ValueError("news_candle_method required for news_candle indicator")
            if self.condition != "fires":
                raise ValueError("news_candle condition must be 'fires'")
        return self


class TriggerRuleCreate(BaseModel):
    """Create a new multi-condition trigger rule."""
    name: str
    watchlist_name: Optional[str] = None
    conid: Optional[int] = None
    symbol: Optional[str] = None
    template_id: Optional[int] = None
    ibkr_mirror_target: Optional[str] = None
    timeframe: Timeframe = "1D"
    scan_interval_seconds: int = 300
    enabled: bool = True
    conditions: list[TriggerConditionPayload]

    @model_validator(mode="after")
    def _validate_scope_and_conditions(self) -> "TriggerRuleCreate":
        _validate_setup_conditions(self.conditions)
        if self.watchlist_name is None and self.conid is None:
            raise ValueError("Rule must have either watchlist_name or conid")
        if not self.conditions:
            raise ValueError("Rule must have at least one condition")
        return self


class TriggerRuleUpdate(BaseModel):
    """Partial update — fields not sent stay as-is."""
    name: Optional[str] = None
    enabled: Optional[bool] = None
    timeframe: Optional[Timeframe] = None
    scan_interval_seconds: Optional[int] = None
    watchlist_name: Optional[str] = None
    conid: Optional[int] = None
    symbol: Optional[str] = None
    ibkr_mirror_target: Optional[str] = None
    conditions: Optional[list[TriggerConditionPayload]] = None

    @model_validator(mode="after")
    def _validate_conditions(self) -> "TriggerRuleUpdate":
        if self.conditions is not None:
            _validate_setup_conditions(self.conditions)
        return self


class TriggerRuleResponse(BaseModel):
    """A trigger rule as returned by the API, with conditions inlined."""
    id: int
    name: str
    enabled: bool
    timeframe: str
    scan_interval_seconds: int
    watchlist_name: Optional[str] = None
    conid: Optional[int] = None
    symbol: Optional[str] = None
    template_id: Optional[int] = None
    ibkr_mirror_target: Optional[str] = None
    revision: int = 1
    conditions: list[TriggerConditionPayload]
    created_at: str
    updated_at: str
    evaluation_mode: Literal["stream", "polling"] = "polling"


class TriggerConditionValue(BaseModel):
    """One condition's measured value at fire time."""
    indicator: str
    condition: str
    threshold: Optional[float] = None
    actual_value: Optional[float] = None
    news_candle_method: Optional[str] = None
    condition_role: Optional[Literal["waiting", "invalidation"]] = None


class TriggerHitResponse(BaseModel):
    id: int
    rule_id: int
    rule_revision: Optional[int] = None
    rule_evaluation_id: Optional[int] = None
    rule_name: Optional[str] = None
    conid: int
    symbol: str
    triggered_at: str
    watchlist_name: Optional[str] = None
    condition_values: list[TriggerConditionValue]
    dismissed_at: Optional[str] = None
    snoozed_until: Optional[str] = None
    # IBKR mirror tracking (populated only when ibkr_mirror_target was set)
    source_watchlist: Optional[str] = None
    target_watchlist: Optional[str] = None
    moved_back: bool = False
    expires_at: Optional[str] = None


SetupPlanTimeframe = Literal["1m", "5m", "15m", "30m", "1h", "4h", "1D", "1W", "1M"]
SetupPlanMonitoringMode = Literal["manual", "automatic"]

_SETUP_PLAN_INDICATORS = {
    "open", "high", "low", "close", "volume", "rsi", "macd",
    "ema_9", "ema_21", "ema_50", "ema_200", "bbands", "vwap",
    "atr", "stoch", "obv", "adx", "news_candle",
}


def _validate_setup_conditions(conditions: list[TriggerConditionPayload]) -> None:
    for item in conditions:
        if item.indicator not in _SETUP_PLAN_INDICATORS:
            raise ValueError(f"unsupported setup rule indicator: {item.indicator}")
        if item.threshold is not None and not math.isfinite(item.threshold):
            raise ValueError("setup rule thresholds must be finite")
        if item.indicator == "news_candle":
            if item.condition != "fires" or item.news_candle_method is None:
                raise ValueError("news_candle requires its existing fires condition and method")
        elif item.condition == "fires" or item.threshold is None:
            raise ValueError("supported setup comparisons require a threshold")


class SetupPlanCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conid: int = Field(gt=0)
    setup_type: Literal["pullback", "breakout", "breakout_retest"]
    waiting_intention: Annotated[str, StringConstraints(
        strip_whitespace=True, min_length=1, max_length=500
    )]
    monitoring_mode: SetupPlanMonitoringMode
    invalidation_reference: Optional[str] = Field(default=None, max_length=500)
    invalidation_condition: Optional[TriggerConditionPayload] = None
    timeframe: Optional[SetupPlanTimeframe] = None
    scan_interval_seconds: Optional[int] = Field(default=None, ge=60)
    conditions: list[TriggerConditionPayload] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_mode_and_conditions(self) -> "SetupPlanCreate":
        if self.monitoring_mode == "manual":
            if self.conditions or self.invalidation_condition or self.timeframe or self.scan_interval_seconds:
                raise ValueError("manual plans cannot include automatic rule settings")
            return self
        _validate_setup_conditions(self.conditions)
        if self.invalidation_condition is not None:
            _validate_setup_conditions([self.invalidation_condition])
        if not self.conditions:
            raise ValueError("automatic plans require at least one waiting condition")
        self.timeframe = self.timeframe or "1D"
        self.scan_interval_seconds = self.scan_interval_seconds or 300
        return self


class SetupPlanUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    setup_type: Optional[Literal["pullback", "breakout", "breakout_retest"]] = None
    waiting_intention: Optional[Annotated[str, StringConstraints(
        strip_whitespace=True, min_length=1, max_length=500
    )]] = None
    monitoring_mode: Optional[SetupPlanMonitoringMode] = None
    invalidation_reference: Optional[str] = Field(default=None, max_length=500)
    invalidation_condition: Optional[TriggerConditionPayload] = None
    timeframe: Optional[SetupPlanTimeframe] = None
    scan_interval_seconds: Optional[int] = Field(default=None, ge=60)
    conditions: Optional[list[TriggerConditionPayload]] = None

    @model_validator(mode="after")
    def _validate_supplied_conditions(self) -> "SetupPlanUpdate":
        if self.conditions is not None:
            _validate_setup_conditions(self.conditions)
        if self.invalidation_condition is not None:
            _validate_setup_conditions([self.invalidation_condition])
        return self


class SetupPlanRuleResponse(BaseModel):
    id: int
    revision: int
    enabled: bool
    timeframe: SetupPlanTimeframe
    scan_interval_seconds: int
    conditions: list[TriggerConditionPayload]
    invalidation_condition: Optional[TriggerConditionPayload] = None


class RuleEvaluationResponse(BaseModel):
    id: int
    plan_id: int
    plan_revision: int
    rule_id: int
    rule_revision: int
    outcome: Literal["matched", "not_matched", "failed", "unavailable"]
    invalidation_outcome: Optional[Literal["matched", "not_matched", "failed", "unavailable"]] = None
    invalidation_failure_code: Optional[str] = None
    invalidation_failure_message: Optional[str] = None
    checked_at: str
    evidence_at: Optional[str] = None
    evidence_session_policy: Optional[Literal["us_equity_extended", "us_equity_rth"]] = None
    condition_values: list[TriggerConditionValue]
    failure_code: Optional[str] = None
    failure_message: Optional[str] = None
    reviewed_at: Optional[str] = None


class SetupPlanSummary(BaseModel):
    id: int
    account_id: str
    account_mode: Literal["paper", "live"]
    conid: int
    symbol: str
    setup_type: Literal["pullback", "breakout", "breakout_retest"]
    waiting_intention: str
    monitoring_mode: SetupPlanMonitoringMode
    invalidation_reference: Optional[str] = None
    invalidation_condition: Optional[TriggerConditionPayload] = None
    rule: Optional[SetupPlanRuleResponse] = None
    lifecycle: Literal["active", "archived"]
    revision: int
    created_at: str
    updated_at: str
    archived_at: Optional[str] = None
    monitoring_health: Literal["not_monitored", "not_checked", "healthy", "unavailable", "overdue"]
    monitoring_due_at: Optional[str] = None
    latest_evaluation: Optional[RuleEvaluationResponse] = None
    unreviewed_match_count: int
    review_evaluation: Optional[RuleEvaluationResponse] = None


class SetupPlanDetail(SetupPlanSummary):
    evaluations: list[RuleEvaluationResponse]
    unreviewed_matches: list[RuleEvaluationResponse]
    hits: list[TriggerHitResponse]


class SetupPlanReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evaluation_ids: list[int] = Field(min_length=1)


class RuleTemplateResponse(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    category: str
    is_builtin: bool
    default_timeframe: str
    conditions: list[TriggerConditionPayload]
    created_at: str


class RuleTemplateCreate(BaseModel):
    """Save a custom template (is_builtin always 0)."""
    name: str
    description: Optional[str] = None
    category: str = "custom"
    default_timeframe: str = "1D"
    conditions: list[TriggerConditionPayload]


class SnoozeHitRequest(BaseModel):
    duration_minutes: int = Field(gt=0, description="Minutes from now to suppress this hit")


# ═══════════════════════════════════════════════════════════════
#  Settings
# ═══════════════════════════════════════════════════════════════


class SettingUpdate(BaseModel):
    """Request body to update a single setting."""
    value: str


class SettingResponse(BaseModel):
    """A single setting key-value pair."""
    key: str
    value: str


# ═══════════════════════════════════════════════════════════════
#  Indicators
# ═══════════════════════════════════════════════════════════════


from models.indicators import (
    IndicatorRequest,
    IndicatorValue,
    IndicatorResult,
    FibonacciLevel,
    FibonacciCandidate,
    FibonacciResult,
    IndicatorComputeResponse,
    FibConfig,
    UpdateFibConfigRequest,
    LockFibonacciRequest,
    LockedFibonacciResponse,
)


class SectorPerformance(BaseModel):
    """
    YTD performance for one sector ETF.
    Used in the Sector Performance bar chart on the dashboard.
    """
    symbol: str                              # ETF ticker (XLK, XLV, etc.)
    name: str                                # Sector name ("Technology", etc.)
    conid: int                               # IBKR contract ID
    lastPrice: Optional[float] = None        # Current price
    changePercent: Optional[float] = None    # Day's % change
    ytdPercent: Optional[float] = None       # Year-to-date % change


class RRGDataPoint(BaseModel):
    """
    One data point on the Relative Rotation Graph.

    RS-Ratio: measures relative trend strength vs benchmark (SPY).
      > 100 = outperforming, < 100 = underperforming.
    RS-Momentum: measures rate of change of RS-Ratio.
      > 100 = improving, < 100 = weakening.

    The 4 quadrants:
      Leading   (Ratio > 100, Momentum > 100) — strong and getting stronger
      Weakening (Ratio > 100, Momentum < 100) — strong but fading
      Lagging   (Ratio < 100, Momentum < 100) — weak and getting weaker
      Improving (Ratio < 100, Momentum > 100) — weak but recovering
    """
    symbol: str
    name: str
    rs_ratio: float                          # Relative strength ratio (centered at 100)
    rs_momentum: float                       # Rate of change of RS-Ratio (centered at 100)
    quadrant: str                            # "leading", "weakening", "lagging", "improving"
    # Trail: last N data points for animated tail
    trail: list[dict[str, float]] = []       # [{"rs_ratio": ..., "rs_momentum": ...}, ...]


class SectorOverviewResponse(BaseModel):
    """Full sector data for the dashboard — performance bars + RRG."""
    performance: list[SectorPerformance]
    rrg: list[RRGDataPoint]


# ═══════════════════════════════════════════════════════════════
#  Watchlists (Phase 3 — task 3.5)
#
#  Watchlists live in IBKR — we don't store them locally.
#  We fetch them fresh from IBKR each time.
# ═══════════════════════════════════════════════════════════════


class WatchlistInfo(BaseModel):
    """Summary of one IBKR watchlist (just ID + name)."""
    id: str
    name: str


class WatchlistItemResponse(BaseModel):
    """
    One instrument in a watchlist, enriched with live quote data.
    conid is the universal key — same as everywhere else in Orbit.
    """
    conid: int
    symbol: str = ""
    companyName: str = ""
    lastPrice: Optional[float] = None
    changePercent: Optional[float] = None
    changeAmount: Optional[float] = None


class WatchlistResponse(BaseModel):
    """Full watchlist with items and live quotes."""
    id: str
    name: str
    items: list[WatchlistItemResponse]


class WatchlistAddRequest(BaseModel):
    """Request body for adding an instrument to a watchlist by conid."""
    conid: int


class WatchlistCreateRequest(BaseModel):
    """Create a new IBKR watchlist."""
    name: str


class WatchlistTickerImportRequest(BaseModel):
    """Create a local watchlist from pasted ticker symbols (D58)."""
    name: str
    tickers: list[str]


class WatchlistMembershipResponse(BaseModel):
    """Watchlist IDs that contain the queried conid."""
    conid: int
    watchlist_ids: list[str]


# ═══════════════════════════════════════════════════════════════
#  Screener (Phase 5 — tasks 5.3–5.6)
# ═══════════════════════════════════════════════════════════════


class DrawingAnchor(BaseModel):
    """A single anchor point for a chart drawing — position in time + price space."""
    time: int    # Unix seconds (same coordinate system as LW Charts)
    price: float


class DrawingStyle(BaseModel):
    """
    Visual styling for a drawing. All fields are optional — the frontend
    applies defaults from the vendored library when fields are absent.
    """
    line_color: Optional[str] = None           # Hex color e.g. "#2962FF"
    line_width: Optional[int] = None           # 1..4 px
    line_style: Optional[Literal["solid", "dashed", "dotted"]] = None
    fill_color: Optional[str] = None           # Rectangles, position tools
    text: Optional[str] = None                 # Text annotations + trade labels


class CreateDrawingRequest(BaseModel):
    """
    POST /drawings — persist a new drawing for an instrument.

    `kind` mirrors the upstream class name lowercased + underscored:
      horizontal_line, trend_line, ray, rectangle, vertical_line,
      text, long_position, short_position, forecast, bars_pattern
    """
    conid: int
    kind: str
    anchors: list[DrawingAnchor]
    style: Optional[DrawingStyle] = None


class UpdateDrawingRequest(BaseModel):
    """
    PUT /drawings/{id} — partial update.
    Only the fields present in the request body are written; the others
    remain unchanged. (Both can be absent — a no-op update is valid.)
    """
    anchors: Optional[list[DrawingAnchor]] = None
    style: Optional[DrawingStyle] = None


class DrawingResponse(BaseModel):
    """Response shape returned by all /drawings endpoints."""
    id: int
    conid: int
    kind: str
    anchors: list[DrawingAnchor]
    style: Optional[DrawingStyle] = None
    created_at: str
    updated_at: Optional[str] = None

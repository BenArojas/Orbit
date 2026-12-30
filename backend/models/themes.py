"""Pydantic request and response schemas for the Themes workspace."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

StockActionSignal = Literal["entry_ready", "trim_strength", "theme_exit", "hold", "wait"]
ThemeAlertState = Literal["normal", "extended", "exit"]
ThemeSource = Literal["curated", "custom"]
ThemeCoverage = Literal["ready", "partial", "pending"]


class ThemeThresholds(BaseModel):
    entry_max_atr: float = Field(default=2.0, ge=0.5, le=4.0)
    trim_min_atr: float = Field(default=5.0, ge=3.0, le=9.0)
    breadth_floor_pct: float = Field(default=45.0, ge=20.0, le=75.0)
    min_price_usd: float = Field(default=10.0, ge=1.0, le=100.0)
    min_avg_dollar_vol: float = Field(default=20_000_000.0, ge=0.0)


class ThemeMarketSummary(BaseModel):
    spy_atr50: float | None = None
    healthy_themes_pct: int = 0
    tracked_count: int = 0


class ThemeSummary(BaseModel):
    id: str
    name: str
    benchmark_symbol: str | None = None
    source: ThemeSource
    category: str = "Custom"
    rank: int
    rs_score: int
    rs_1m_pct: float | None = None
    rs_3m_pct: float | None = None
    rs_6m_pct: float | None = None
    weeks_leading: int = 0
    weeks_above_sma50: int = 0
    breadth_pct: float | None = None
    group_atr50: float | None = None
    group_pct50: float | None = None
    alert_state: ThemeAlertState = "normal"
    posture_note: str = ""
    coverage: ThemeCoverage = "pending"
    constituent_count: int = 0


class HeldStockSummary(BaseModel):
    shares: float
    plan_id: str | None = None
    trims_logged: int = 0
    remaining_pct_estimate: float | None = None


class StockSparkline(BaseModel):
    closes: list[float] = Field(default_factory=list)
    sma50: list[float] = Field(default_factory=list)


class ThemeStockRow(BaseModel):
    symbol: str
    conid: int | None = None
    name: str
    rank_in_theme: int
    price: float
    sma50: float
    sma50_rising: bool
    atr14: float
    atr_from_sma50: float
    pct_from_sma50: float
    stretch_percentile_1y: int | None = None
    rs_percentile: int
    rs_new_high: bool = False
    stage2_pass: bool = False
    setup_tag: str | None = None
    action_signal: StockActionSignal = "wait"
    held_summary: HeldStockSummary | None = None
    sparkline: StockSparkline = Field(default_factory=StockSparkline)
    note: str = ""


class EmergingCluster(BaseModel):
    id: str
    label: str
    symbols: list[str]
    avg_rs_percentile: float
    stock_count: int


class ThemesBoardResponse(BaseModel):
    as_of_session: str | None = None
    market_summary: ThemeMarketSummary
    thresholds: ThemeThresholds
    themes: list[ThemeSummary] = Field(default_factory=list)
    emerging_clusters: list[EmergingCluster] = Field(default_factory=list)
    actionable_hold_count: int = 0
    refreshing: bool = False


class ThemeDetailResponse(BaseModel):
    theme: ThemeSummary
    stocks: list[ThemeStockRow] = Field(default_factory=list)
    missing_symbols: list[str] = Field(default_factory=list)


class ThemeHoldItem(BaseModel):
    symbol: str
    conid: int | None = None
    plan_id: str | None = None
    theme_id: str | None = None
    theme_name: str
    theme_rank: int | None = None
    theme_weeks_leading: int = 0
    theme_breadth_pct: float | None = None
    shares: float
    avg_cost: float | None = None
    price: float
    sma50: float
    atr_from_sma50: float
    pct_from_sma50: float
    trims_logged: int = 0
    action_signal: StockActionSignal = "hold"
    guidance: str = ""


class ThemeHoldsResponse(BaseModel):
    items: list[ThemeHoldItem] = Field(default_factory=list)
    thresholds: ThemeThresholds


class CustomThemeCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=64)
    benchmark_symbol: str | None = Field(default=None, max_length=12)
    symbols: list[str] = Field(min_length=1, max_length=30)


class CustomThemeUpdateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=64)
    benchmark_symbol: str | None = Field(default=None, max_length=12)
    symbols: list[str] = Field(min_length=1, max_length=30)


class CustomThemeRecord(BaseModel):
    id: str
    name: str
    benchmark_symbol: str | None = None
    symbols: list[str]
    created_at: str
    updated_at: str


class TrimEventCreateRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=12)
    theme_id: str | None = None
    trimmed_pct: float = Field(default=30.0, gt=0.0, le=100.0)
    price: float = Field(gt=0.0)
    atr_from_sma50: float | None = None
    note: str = Field(default="", max_length=240)


class TrimEventRecord(BaseModel):
    id: int
    symbol: str
    theme_id: str | None = None
    trimmed_pct: float
    price: float
    atr_from_sma50: float | None = None
    note: str
    created_at: str

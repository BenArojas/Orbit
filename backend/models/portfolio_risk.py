"""Pydantic models for Portfolio Risk, Exposure, and Correlation Lens."""
from __future__ import annotations

from pydantic import BaseModel, Field


class SectorExposureRow(BaseModel):
    sector: str
    sector_etf: str | None = None
    market_value: float
    weight_pct: float
    warning: bool


class PositionRiskRow(BaseModel):
    conid: int
    symbol: str
    sector: str
    market_value: float
    risk_at_stop: float | None
    protected: bool
    beta_to_spy: float | None


class CorrelationPair(BaseModel):
    conid: int
    symbol: str
    correlation_60d: float
    shared_sessions: int


class PortfolioRiskResponse(BaseModel):
    as_of: str
    account_value: float | None
    total_heat_dollars: float
    total_heat_pct_nlv: float | None
    unprotected_positions: int
    spy_beta_weighted_dollars: float | None
    spy_1pct_move_dollars: float | None
    spy_1pct_summary: str
    sector_concentration_threshold_pct: float = 30.0
    sector_warnings: list[SectorExposureRow] = Field(default_factory=list)
    sectors: list[SectorExposureRow] = Field(default_factory=list)
    positions: list[PositionRiskRow] = Field(default_factory=list)
    correlation_matrix: dict[str, dict[str, float | None]] | None = None


class PlanCorrelationResponse(BaseModel):
    conid: int
    symbol: str
    threshold: float = 0.75
    has_warning: bool
    highest_match: CorrelationPair | None = None
    matches: list[CorrelationPair] = Field(default_factory=list)
    summary: str | None = None

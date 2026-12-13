"""Pydantic models for whole-market live IBKR scanner presets, snapshots, and legacy rows."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ScannerPresetId = Literal[
    "top_gainers",
    "unusual_volume",
    "gapping_up_3pct",
    "near_52w_highs",
    "high_option_activity",
]

BoardState = Literal["fresh", "partial", "unavailable", "disconnected"]
LegacyFilterState = Literal["verified", "unverified"]


class ScannerHygieneFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    min_price: float = Field(default=5.0, ge=0.5, le=10000.0)
    min_avg_dollar_volume: float = Field(default=5_000_000.0, ge=0.0)
    min_daily_swing_pct: float = Field(default=1.5, ge=0.0, le=100.0)
    max_daily_swing_pct: float | None = Field(default=None, ge=0.0, le=200.0)
    limit: int = Field(default=25, ge=5, le=50)


class ScannerPresetMeta(BaseModel):
    id: ScannerPresetId
    label: str
    description: str
    scan_code: str
    location_code: str
    instrument: str


class ScannerRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preset_id: ScannerPresetId = "top_gainers"
    filters: ScannerHygieneFilters = Field(default_factory=ScannerHygieneFilters)
    force_refresh: bool = False


class ScannerRow(BaseModel):
    rank: int
    conid: int
    symbol: str
    company_name: str | None = None
    last_price: float | None = None
    change_pct: float | None = None
    gap_pct: float | None = None
    volume: float | None = None
    avg_dollar_volume: float | None = None
    session_dollar_volume: float | None = None
    daily_swing_pct: float | None = None
    scan_value: str | None = None
    sector_etf: str | None = None
    filter_state: LegacyFilterState = "unverified"


class ScannerRunResponse(BaseModel):
    preset_id: ScannerPresetId
    label: str
    scan_code: str
    location_code: str
    as_of: str
    cached: bool
    filtered_out_count: int
    unverified_count: int = 0
    items: list[ScannerRow]
    note: str | None = None


class BoardRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preset_id: ScannerPresetId = "top_gainers"
    filters: ScannerHygieneFilters = Field(default_factory=ScannerHygieneFilters)


class BrokerCandidate(BaseModel):
    conid: int
    symbol: str
    company_name: str | None = None
    provider_rank: int
    scan_value: str | None = None


class BoardSnapshot(BaseModel):
    connection_id: str | None = None
    snapshot_id: str | None = None
    preset_id: ScannerPresetId
    source_as_of: str | None = None
    served_at: str
    cached: bool
    state: BoardState
    note: str | None = None
    rows: list[BrokerCandidate]

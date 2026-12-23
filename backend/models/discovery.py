"""Pydantic models for bounded discovery evidence and warm price reads."""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

FilterState = Literal["verified", "filtered", "missing", "pending"]
PriceState = Literal["live", "delayed", "stale", "missing"]
EvidenceQuality = Literal["complete", "partial", "missing"]


class CompactBar(BaseModel):
    session: str
    open: float
    high: float
    low: float
    close: float
    volume: float | None = None


class FilterMetrics(BaseModel):
    last_price: float | None = None
    avg_dollar_volume_20d: Decimal | None = None
    range_pct: float | None = None


class FilterDecision(BaseModel):
    state: FilterState
    reasons: list[str] = Field(default_factory=list)


class EvidenceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    connection_id: str = Field(min_length=1, max_length=128)
    snapshot_id: str | None = Field(default=None, max_length=128)
    conids: list[int] = Field(min_length=1, max_length=3)

    @field_validator("conids")
    @classmethod
    def _validate_conids(cls, values: list[int]) -> list[int]:
        if any(c <= 0 for c in values):
            raise ValueError("All conids must be positive integers.")
        if len(set(values)) != len(values):
            raise ValueError("conids must be unique.")
        return values


class RowError(BaseModel):
    conid: int
    code: str
    retry_after_ms: int | None = None


class Evidence(BaseModel):
    conid: int
    symbol: str
    sector_etf: str | None = None
    sector_source: str | None = None
    sector_mapping_status: str | None = None
    rs_percentile: float | None = None
    analysis: dict[str, Any]
    daily_as_of: str | None = None
    intraday_as_of: str | None = None
    valid_until: str | None = None
    avg_dollar_volume_20d: float | None = None
    range_pct: float | None = None
    session_dollar_volume: float | None = None
    filter_state: FilterState
    filter_reasons: list[str] = Field(default_factory=list)
    chart: list[CompactBar] = Field(default_factory=list)
    quality: EvidenceQuality = "complete"
    missing: list[str] = Field(default_factory=list)
    evidence_ref: str | None = None


class EvidenceBatch(BaseModel):
    connection_id: str
    snapshot_id: str | None = None
    checked_at: str
    session_date: str | None = None
    posture: str | None = None
    rules_revision: str
    leader_revision: str | None = None
    items: list[Evidence] = Field(default_factory=list)
    errors: list[RowError] = Field(default_factory=list)


class PriceObservation(BaseModel):
    conid: int
    last: float | None = None
    prior_close: float | None = None
    high: float | None = None
    low: float | None = None
    volume: float | None = None
    received_at: str | None = None
    valid_until: str | None = None
    market_data_type: str = "unknown"
    state: PriceState = "missing"


class PriceBatch(BaseModel):
    connection_id: str | None = None
    served_at: str
    items: list[PriceObservation] = Field(default_factory=list)

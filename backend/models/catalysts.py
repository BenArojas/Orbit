"""Pydantic models for earnings, dividend, and news catalyst data."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

CatalystStatus = Literal["available", "none_scheduled", "unavailable"]
CatalystSource = Literal["ibkr_wsh", "ibkr_news", "calendar_cache", "unavailable"]


class CatalystSnapshot(BaseModel):
    conid: int
    symbol: str
    earnings_date: str | None = None
    days_to_earnings: int | None = None
    earnings_status: CatalystStatus = "unavailable"
    ex_dividend_date: str | None = None
    days_to_dividend: int | None = None
    dividend_status: CatalystStatus = "unavailable"
    recent_news_count_24h: int | None = None
    latest_headline: str | None = None
    has_orb_catalyst: bool | None = None
    source: CatalystSource = "unavailable"
    as_of: str
    note: str | None = None


class CatalystBatchItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conid: int = Field(gt=0)
    symbol: str | None = None


class CatalystBatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[CatalystBatchItem] = Field(min_length=1, max_length=60)


class CatalystBatchResponse(BaseModel):
    items: dict[str, CatalystSnapshot]

"""Schemas for Pre-Market and Post-Close session briefs."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from models.agent_runtime import CoachingCheck, DebriefMetrics, ProviderSelection

SessionBriefPhase = Literal["pre_market", "close"]


class SessionBriefRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    phase: SessionBriefPhase = "pre_market"
    date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    include_ai: bool = True
    connection: ProviderSelection | None = None


class PreMarketMetrics(BaseModel):
    session_date: str
    posture: Literal["healthy", "selective", "defensive"] | None = None
    leading_sectors: list[str] = Field(default_factory=list)
    lagging_sectors: list[str] = Field(default_factory=list)
    overnight_open_plans: int = 0
    watching_plans: int = 0
    active_alerts: int = 0
    earnings_within_5d: list[str] = Field(default_factory=list)
    top_matched_symbols: list[str] = Field(default_factory=list)


class SessionBriefResponse(BaseModel):
    phase: SessionBriefPhase
    status: Literal["answered", "local_only", "unavailable"]
    pre_market: PreMarketMetrics | None = None
    debrief: DebriefMetrics | None = None
    content: str
    checks: list[CoachingCheck]
    shared_positions: bool
    used_memory: bool

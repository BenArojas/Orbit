"""Pydantic v2 models for the conversational thesis-to-plan builder."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ThesisBuilderState = Literal[
    "needs_input",
    "select_alternatives",
    "confirmed",
    "cancelled",
    "unavailable",
]
ThesisAlternativeName = Literal["Intraday", "Swing", "Options"]


class ThesisMarketSummary(BaseModel):
    bid: float | None = None
    ask: float | None = None
    market_data_type: str | None = None
    entry_data_eligible: bool = False
    typical_move: str | None = None
    max_risk: str | None = None
    daily_loss_limit: str | None = None


class ThesisAlternativeSummary(BaseModel):
    name: ThesisAlternativeName
    available: bool
    instrument: Literal["stock", "option"] | None = None
    contract: str | None = None
    quantity: int | None = None
    entry: str | None = None
    trigger: str | None = None
    stop: str | None = None
    targets: list[str] = Field(default_factory=list)
    planned_risk: str | None = None
    reason: str | None = None


class ThesisBuilderCard(BaseModel):
    kind: Literal["thesis_builder"] = "thesis_builder"
    id: str
    thread_id: str
    interrupt_id: str | None = None
    state: ThesisBuilderState
    notes: str
    symbol: str | None = None
    horizon: Literal["intraday", "swing"] | None = None
    risk_budget: str | None = None
    entry_idea: str | None = None
    invalidation_idea: str | None = None
    missing_pieces: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    market: ThesisMarketSummary | None = None
    alternatives: list[ThesisAlternativeSummary] = Field(default_factory=list)
    saved_plan_ids: list[str] = Field(default_factory=list)
    saved_names: list[ThesisAlternativeName] = Field(default_factory=list)
    error_message: str | None = None


class ThesisResumeEdits(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["submit_inputs", "revise_inputs", "confirm_selection"]
    symbol: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9.]{0,9}$")
    horizon: Literal["intraday", "swing"] | None = None
    risk_budget: str | None = None
    selected_alternatives: list[ThesisAlternativeName] = Field(default_factory=list)

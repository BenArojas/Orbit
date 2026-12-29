"""Pydantic v2 contracts for dynamic inline cards emitted during AgentDock streaming."""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field

from models.agent_analytics import ReviewAnalyticsCard
from models.agent_hitl import HitlAlertCard, HitlDraftCard
from models.agent_rag import RagCitationsCard
from models.agent_specialists import SpecialistInvestigationCard
from models.agent_thesis_builder import ThesisBuilderCard

CardStatus = Literal["available", "partial", "unavailable"]
ProgressState = Literal["running", "done"]
InlineToolName = Literal[
    "market_quote",
    "ticker_technicals",
    "playbook_evaluation",
    "propose_price_alert",
    "propose_plan_draft",
    "start_thesis_builder",
    "search_trading_memory",
    "analyze_review_sql",
    "run_specialist_investigation",
]


class AgentStreamProgress(BaseModel):
    """Lightweight tool-call progress indicator shown while AgentDock streams."""

    id: str
    tool: InlineToolName
    symbol: str
    label: str
    state: ProgressState


class MarketQuoteCard(BaseModel):
    """Inline snapshot of a live or delayed quote returned by `market_quote`."""

    kind: Literal["market_quote"] = "market_quote"
    id: str
    symbol: str
    status: CardStatus
    bid: float | None = None
    ask: float | None = None
    market_data_type: str | None = None
    entry_data_eligible: bool = False
    freshness: str | None = None


class TickerTechnicalsCard(BaseModel):
    """Inline technical summary returned by `ticker_technicals`."""

    kind: Literal["ticker_technicals"] = "ticker_technicals"
    id: str
    symbol: str
    status: CardStatus
    daily_as_of: str | None = None
    last_close: float | None = None
    sma_20: float | None = None
    sma_50: float | None = None
    sma_200: float | None = None
    adr_20d_pct: float | None = None
    sector_etf: str | None = None
    rs_percentile: float | None = None
    market_posture: str | None = None
    earnings_days: int | None = None


class PlaybookRuleCheck(BaseModel):
    """Single rule evaluation projected from a playbook check."""

    rule: str
    observed: str | float | int | bool | None = None
    required: str | float | int | bool | None = None
    passed: bool | None = None


class PlaybookCardItem(BaseModel):
    """Evaluated playbook entry rendered inside `PlaybookEvaluationCard`."""

    id: str
    match: bool | None = None
    near_miss: bool = False
    rules: list[PlaybookRuleCheck] = Field(default_factory=list)


class PlaybookEvaluationCard(BaseModel):
    """Inline playbook evaluation returned by `playbook_evaluation`."""

    kind: Literal["playbook_evaluation"] = "playbook_evaluation"
    id: str
    symbol: str
    status: CardStatus
    daily_as_of: str | None = None
    market_posture: str | None = None
    rs_percentile: float | None = None
    playbooks: list[PlaybookCardItem] = Field(default_factory=list)


AgentInlineCard = Annotated[
    MarketQuoteCard
    | TickerTechnicalsCard
    | PlaybookEvaluationCard
    | HitlAlertCard
    | HitlDraftCard
    | ThesisBuilderCard
    | RagCitationsCard
    | ReviewAnalyticsCard
    | SpecialistInvestigationCard,
    Field(discriminator="kind"),
]

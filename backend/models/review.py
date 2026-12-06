"""Public, redacted journal response and Track 5 Review Performance Lab contracts."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from models.agent_runtime import MemoryStat

QuickTag = Literal["A+ setup", "chased", "early exit", "widened stop", "chop"]
MarketPosture = Literal["healthy", "selective", "defensive"]
DisciplineTag = Literal["followed_plan", "widened_stop", "early_exit", "widened_and_early", "open"]
TimeOfDayBucket = Literal["premarket", "open_drive", "midday", "power_hour", "after_hours", "unknown"]


class TimelineEvent(BaseModel):
    id: str
    at: str | None
    kind: Literal["revision", "submission", "order", "fill", "management"]
    label: str
    detail: str | None = None


class ExecutionQuality(BaseModel):
    planned_entry: str | None = None
    avg_entry: str | None = None
    slippage_cents: str | None = None
    slippage_r: str | None = None


class TradeExcursion(BaseModel):
    mae_usd: str | None = None
    mae_r: str | None = None
    mfe_usd: str | None = None
    mfe_r: str | None = None
    source: Literal["cached_daily_bars", "unavailable"] = "unavailable"


class TradeJournal(BaseModel):
    tags: list[QuickTag] = Field(default_factory=list)
    notes: str = ""
    market_posture: MarketPosture | None = None
    updated_at: str | None = None


class TradeJournalUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tags: list[QuickTag] = Field(default_factory=list, max_length=5)
    notes: str = Field(default="", max_length=2000)
    market_posture: MarketPosture | None = None


class TradeStory(BaseModel):
    plan_id: str
    conid: int
    symbol: str | None
    instrument: Literal["stock", "option", "option_spread"]
    direction: Literal["long", "short"] = "long"
    playbook: str
    traded_revision: int | None
    status: Literal["open", "closed", "unresolved"]
    opened_at: str | None = None
    closed_at: str | None
    planned_risk_usd: str | None
    net_realized_usd: str | None
    realized_r: str | None
    execution_quality: ExecutionQuality = Field(default_factory=ExecutionQuality)
    excursion: TradeExcursion = Field(default_factory=TradeExcursion)
    discipline: DisciplineTag = "open"
    time_of_day: TimeOfDayBucket = "unknown"
    journal: TradeJournal = Field(default_factory=TradeJournal)
    timeline: list[TimelineEvent]


class UnmatchedExecution(BaseModel):
    kind: Literal["execution"]
    id: str
    conid: int
    symbol: str | None
    at: str | None
    side: str
    quantity: str
    price: str
    reason: str


class UnmatchedPositionChange(BaseModel):
    kind: Literal["position_change"]
    id: str
    conid: int
    symbol: str | None
    observed_from: str
    observed_to: str
    before: str
    after: str
    unexplained_delta: str


UnmatchedActivity = Annotated[UnmatchedExecution | UnmatchedPositionChange, Field(discriminator="kind")]


class EquityPoint(BaseModel):
    at: str
    plan_id: str
    symbol: str | None
    trade_usd: str
    cumulative_usd: str
    trade_r: str | None
    cumulative_r: str | None
    drawdown_usd: str
    drawdown_r: str | None


class SliceStat(BaseModel):
    key: str
    label: str
    trades: int
    wins: int
    win_rate: str
    average_r: str | None
    total_r: str | None
    net_realized_usd: str


class PerformanceSummary(BaseModel):
    closed_trades: int
    wins: int
    losses: int
    win_rate: str | None
    net_realized_usd: str
    profit_factor: str | None
    profit_factor_status: Literal["available", "no_losses", "unavailable"]
    expectancy_usd: str | None
    expectancy_r: str | None
    max_drawdown_usd: str
    max_drawdown_r: str | None
    avg_slippage_cents: str | None
    avg_slippage_r: str | None


class ReviewAnalytics(BaseModel):
    summary: PerformanceSummary
    equity_curve: list[EquityPoint]
    discipline: list[SliceStat]
    by_posture: list[SliceStat]
    by_time_of_day: list[SliceStat]


class ReplayCandle(BaseModel):
    time: int
    open: float
    high: float
    low: float
    close: float
    volume: float


class ReplayMarker(BaseModel):
    id: str
    time: int | None
    at: str | None
    price: float | None
    kind: Literal["entry", "stop_move", "partial_trim", "target", "exit"]
    label: str
    detail: str | None = None


class ReplayLevel(BaseModel):
    kind: Literal["entry", "initial_stop", "final_stop", "target"]
    label: str
    price: float


class TradeReplayResponse(BaseModel):
    plan_id: str
    conid: int
    symbol: str | None
    instrument: Literal["stock", "option", "option_spread"]
    direction: Literal["long", "short"]
    timeframe: Literal["1d"] = "1d"
    bars_available: bool
    candles: list[ReplayCandle]
    markers: list[ReplayMarker]
    levels: list[ReplayLevel]


class ReviewSnapshot(BaseModel):
    connected: bool = True
    account_mode: Literal["paper", "live", "disconnected"] = "paper"
    trades: list[TradeStory]
    playbooks: list[MemoryStat]
    unmatched: list[UnmatchedActivity]
    memory: list[MemoryStat] | None
    last_reconciled_at: str | None
    analytics: ReviewAnalytics

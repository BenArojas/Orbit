"""Public, redacted journal response."""
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from models.agent_runtime import MemoryStat


class TimelineEvent(BaseModel):
    id: str
    at: str | None
    kind: Literal["revision", "submission", "order", "fill", "management"]
    label: str
    detail: str | None = None


class TradeStory(BaseModel):
    plan_id: str
    conid: int
    symbol: str | None
    instrument: Literal["stock", "option"]
    playbook: str
    traded_revision: int | None
    status: Literal["open", "closed", "unresolved"]
    closed_at: str | None
    planned_risk_usd: str | None
    net_realized_usd: str | None
    realized_r: str | None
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


class ReviewSnapshot(BaseModel):
    trades: list[TradeStory]
    playbooks: list[MemoryStat]
    unmatched: list[UnmatchedActivity]
    memory: list[MemoryStat] | None
    last_reconciled_at: str | None

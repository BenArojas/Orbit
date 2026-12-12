from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Literal, TypedDict

from pydantic import BaseModel

from models.plan_engine import OptionAnchorSpec, PlanDraft
from models.tws_execution_assistant import MarketDataType, PositionSnapshot, QuoteSnapshot, ReconciliationSnapshot


class SkippedExit(TypedDict):
    plan_id: str
    symbol: str
    reason: str


@dataclass
class OptionEvidence:
    draft: PlanDraft
    now: datetime
    account: str | None
    orders: dict[str, dict]
    fills: list[dict]
    holdings: list[PositionSnapshot]
    has_working_entry: bool = False
    ownership_reason: str | None = None
    contracts: dict[int, dict] = field(default_factory=dict)
    quotes: dict[int, QuoteSnapshot] = field(default_factory=dict)


@dataclass
class OptionFills:
    bought: Decimal = Decimal(0)
    sold: Decimal = Decimal(0)
    debit: Decimal = Decimal(0)
    proceeds: Decimal = Decimal(0)
    fees: Decimal | None = Decimal(0)
    reason: str | None = None


class OptionQuote(BaseModel):
    price: Decimal | None = None
    method: Literal["last", "midpoint"] | None = None
    source: MarketDataType = "unknown"
    received_at: datetime | None = None
    age_seconds: float | None = None
    greeks: dict[str, float | None] | None = None


class OptionLeg(BaseModel):
    conid: int
    side: Literal["long", "short"]
    quantity: Decimal | None
    strike: Decimal | None
    right: str | None
    expiry: str | None
    quote: OptionQuote


class OptionUnderlying(BaseModel):
    conid: int
    symbol: str
    asset_type: Literal["stock", "index"] | None = None
    quote: OptionQuote


class OptionPosition(BaseModel):
    kind: Literal["option", "option_spread"]
    symbol: str
    state: Literal["armed", "open", "closed", "check_positions", "disconnected_at_broker"]
    quantity: Decimal | None
    entered: Decimal
    exited: Decimal
    entry_limit: Decimal
    entry_debit: Decimal | None
    entry_cost: Decimal | None
    open_pnl: Decimal | None = None
    realized_pnl: Decimal | None = None
    mark: Decimal | None = None
    multiplier: Decimal | None = None
    fees: Decimal | None
    expiry: str | None
    days_to_expiry: int | None = None
    underlying: OptionUnderlying | None
    levels: OptionAnchorSpec | None
    legs: list[OptionLeg]
    quote_source: MarketDataType = "unknown"
    attention_reason: str | None


@dataclass
class OptionExitScope:
    account: str | None
    reconciliation: ReconciliationSnapshot | None = None
    blocked_contracts: dict[int, str] = field(default_factory=dict)
    blocked_plans: dict[str, str] = field(default_factory=dict)
    option_contracts: set[int] = field(default_factory=set)
    spread_plans: set[str] = field(default_factory=set)
    spread_contracts: set[int] = field(default_factory=set)
    spread_owners: dict[int, set[str]] = field(default_factory=dict)
    occupied_spreads: dict[str, SkippedExit] = field(default_factory=dict)
    unfilled_spreads: dict[str, list[tuple[int, str]]] = field(default_factory=dict)
    signed_positions: dict[int, Decimal] = field(default_factory=dict)
    verified_position_accounts: set[int] = field(default_factory=set)
    option_quantities: dict[str, Decimal] = field(default_factory=dict)
    option_owners: dict[int, set[str]] = field(default_factory=dict)
    plan_working_orders: dict[str, list[int]] = field(default_factory=dict)
    external_working_orders: dict[int, list[int]] = field(default_factory=dict)
    option_scope_reason: str | None = None
    position_evidence: dict[str, OptionEvidence] = field(default_factory=dict)

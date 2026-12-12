from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from models.plan_engine import Money

PendingOptionExit = Literal["reserved", "working", "partially_filled", "cancel_pending", "uncertain"]
TerminalOptionExit = Literal["filled", "canceled", "not_sent"]


class OptionExitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_id: str = Field(min_length=1, max_length=64)
    quantity: int = Field(strict=True, gt=0, le=10000)
    limit_price: Money


class ConfirmedOptionExit(OptionExitRequest):
    preview_token: str = Field(min_length=32, max_length=4096)
    idempotency_key: str = Field(min_length=16, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    confirmed: Literal[True]


class CancelOptionExit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_id: str = Field(min_length=1, max_length=64)
    order_ref: str = Field(min_length=1, max_length=200)
    confirmed: Literal[True]


class OptionExitPreview(BaseModel):
    plan_id: str
    symbol: str
    quantity: int
    open_quantity: int
    remaining_quantity: int
    limit_price: Decimal
    min_tick: Decimal
    bid: Decimal
    ask: Decimal
    gross_proceeds: Decimal
    gross_pnl: Decimal
    remaining_debit: Decimal
    exchange: str
    expires_at: datetime
    preview_token: str
    order_type: Literal["LMT"] = "LMT"
    tif: Literal["DAY"] = "DAY"
    paper_only: Literal[True] = True


class OptionExitResult(BaseModel):
    plan_id: str
    order_ref: str
    status: PendingOptionExit | TerminalOptionExit
    quantity: int
    limit_price: Decimal
    filled_quantity: int | None = None
    order_id: int | None = None
    can_cancel: bool = False
    reason: str | None = None
    paper_only: Literal[True] = True


class OptionExitStatus(BaseModel):
    available: bool
    active: OptionExitResult | None = None
    reason: str | None = None


class OptionExitObservation(BaseModel):
    order_id: int
    status: str
    filled: Decimal | None = None

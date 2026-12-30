"""Persistent Phase 2 plan contracts. Decimal values serialize as strings."""
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

Money = Annotated[Decimal, Field(gt=0, allow_inf_nan=False, max_digits=18, decimal_places=8)]
ExecutionStyle = Literal["standard", "adaptive_normal", "adaptive_urgent", "midprice"]
Direction = Literal["long", "short"]


class OptionSpreadSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    spread_type: Literal["bull_call", "bear_put"]
    long_conid: int = Field(gt=0)
    short_conid: int = Field(gt=0)
    long_strike: Money
    short_strike: Money
    expiry: str = Field(pattern=r"^\d{8}$")
    right: Literal["C", "P"]
    underlying_conid: int = Field(gt=0)
    underlying_symbol: str = Field(min_length=1, max_length=12)

    @model_validator(mode="after")
    def validate_vertical(self):
        if self.long_conid == self.short_conid:
            raise ValueError("Vertical spread requires two distinct option contracts")
        if self.spread_type == "bull_call" and (self.right != "C" or self.long_strike >= self.short_strike):
            raise ValueError("Bull call spread requires calls with long strike below short strike")
        if self.spread_type == "bear_put" and (self.right != "P" or self.long_strike <= self.short_strike):
            raise ValueError("Bear put spread requires puts with long strike above short strike")
        return self


class OptionAnchorSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    underlying_conid: int = Field(gt=0)
    underlying_symbol: str = Field(min_length=1, max_length=12)
    direction: Literal["up", "down"]
    trigger_price: Money
    target_price: Money
    stop_price: Money | None = None
    trigger_condition: Literal["above", "below"]


class PlanDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conid: int = Field(gt=0)
    instrument: Literal["stock", "option", "option_spread"] = "stock"
    entry: Money
    trigger: Money | None = None
    stop: Money | None = None
    targets: list[Money] = Field(default_factory=list, max_length=2)
    risk_budget: Money
    horizon: Literal["intraday", "swing"] = "swing"
    entry_expires_at: AwareDatetime | None = None
    playbook: Literal["lpb", "bo", "bor", "ath", "orb"] | None = None
    watching: bool = False
    direction: Direction = "long"
    parent_plan_id: str | None = Field(default=None, min_length=1, max_length=64)
    execution_style: ExecutionStyle = "standard"
    spread: OptionSpreadSpec | None = None
    option_anchor: OptionAnchorSpec | None = None
    paper_only: bool = False

    @model_validator(mode="after")
    def price_order(self):
        if self.instrument == "stock":
            self._validate_stock_fields()
        else:
            if self.direction == "short":
                raise ValueError("Short-selling plans are supported for stocks/ETFs only")
            if self.parent_plan_id is not None:
                raise ValueError("Controlled pyramid adds are supported for stock plans only")
            self._validate_option_fields()
        return self

    def _validate_stock_fields(self) -> None:
        if self.spread is not None or self.option_anchor is not None:
            raise ValueError("Stock plans cannot include option spread or option anchor fields")
        if self.direction == "short":
            self._validate_short_stock_fields()
            return
        if self.stop is None or self.stop >= self.entry:
            raise ValueError("A stock plan requires a positive stop below its worst entry")
        if not self.targets or any(t <= self.entry for t in self.targets) or self.targets != sorted(set(self.targets)):
            raise ValueError("Stock targets must be increasing and above the entry limit")
        if self.trigger is not None and not (self.stop < self.trigger <= self.entry):
            raise ValueError("Breakout trigger must be above the stop and at or below the limit")

    def _validate_short_stock_fields(self) -> None:
        if self.stop is None or self.stop <= self.entry:
            raise ValueError("A short stock plan requires a protective stop above its worst entry")
        if not self.targets or any(t >= self.entry for t in self.targets) or self.targets != sorted(set(self.targets), reverse=True):
            raise ValueError("Short stock targets must be decreasing and below the entry limit")
        if self.trigger is not None and not (self.entry <= self.trigger < self.stop):
            raise ValueError("Short breakdown trigger must be below the stop and at or above the limit")

    def _validate_option_fields(self) -> None:
        if self.trigger is not None or self.stop is not None or self.targets:
            raise ValueError("Long options are premium-risked limit entries without brackets or automatic targets")
        if self.execution_style == "midprice":
            raise ValueError("MidPrice orders are supported for stocks/ETFs only, not options")
        if self.instrument == "option" and self.spread is not None:
            raise ValueError("Single-leg option plans cannot include spread legs")
        if self.instrument == "option_spread":
            if self.spread is None:
                raise ValueError("Vertical spread plans require spread leg specifications")
            if self.spread.long_conid != self.conid:
                raise ValueError("Vertical spread conid must match spread.long_conid")
            width = abs(self.spread.short_strike - self.spread.long_strike)
            if self.entry >= width:
                raise ValueError("Net debit limit must be strictly less than spread width")


class PlanRevision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    based_on: int = Field(ge=1)
    accept: Literal[True]
    draft: PlanDraft


class GuardSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_risk: Money = Decimal("600")
    daily_loss_limit: Money = Decimal("900")
    max_spread: Money = Decimal("0.03")
    chase: Money = Decimal("0.05")
    cooldown_minutes: int = Field(default=15, ge=0, le=1440)
    earnings_guard_days: int = Field(default=3, ge=0, le=30)
    earnings_guard_mode: Literal["warn", "block", "off"] = "warn"


class PlanSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1)


class PlanSubmission(PlanSelection):
    idempotency_key: str = Field(min_length=8, max_length=128)
    confirmed_hold: Literal[True]


class PlanCancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: Literal["owner_cancel"] = "owner_cancel"


class TightenStopRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    new_stop: Money | None = None


class WidenPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    new_stop: Money


class WidenStopRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    new_stop: Money
    expected_stop: Money
    reason: str = Field(min_length=8, max_length=240)
    confirmed_hold: Literal[True]

    @model_validator(mode="after")
    def clean_reason(self):
        if len(self.reason.strip()) < 8:
            raise ValueError("Provide a short reason (at least 8 characters) to widen your stop")
        self.reason = self.reason.strip()
        return self


class ForkChoiceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    choice: Literal["keep", "stop_to_entry", "exit"]
    auto_expired: bool = False


class ProtectHoldingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stop_price: Money


class WorkingOrderCancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmed_hold: bool = False


class RiskPlanSelection(PlanSelection):
    plan_id: str = Field(min_length=1, max_length=100)


class RiskProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plans: list[RiskPlanSelection] = Field(min_length=1, max_length=3)
    risk_budget: Money

    @model_validator(mode="after")
    def unique_plans(self):
        if len({plan.plan_id for plan in self.plans}) != len(self.plans):
            raise ValueError("Select each plan only once")
        return self


class RiskAcceptance(RiskProposal):
    accept: Literal[True]


class PlaybookPostures(BaseModel):
    postures: list[Literal["healthy", "selective", "defensive"]] = Field(default_factory=lambda: ["healthy", "selective"], max_length=3)


class LeaderPullbackRules(PlaybookPostures):
    model_config = ConfigDict(extra="forbid")
    rs: int = Field(default=90, ge=1, le=99)
    zone: float = Field(default=2, gt=0, le=20, allow_inf_nan=False)
    atr: float = Field(default=1, gt=0, le=10, allow_inf_nan=False)


class BreakoutRules(PlaybookPostures):
    model_config = ConfigDict(extra="forbid")
    postures: list[Literal["healthy", "selective", "defensive"]] = Field(default_factory=lambda: ["healthy"], max_length=3)
    base: int = Field(default=15, ge=3, le=100)
    vol: float = Field(default=1.5, gt=0, le=20, allow_inf_nan=False)
    maxStop: float = Field(default=8, gt=0, le=30, allow_inf_nan=False)
    volume_days: int = Field(default=20, ge=5, le=100)


class RetestRules(PlaybookPostures):
    model_config = ConfigDict(extra="forbid")
    days: int = Field(default=10, ge=1, le=100)
    near: float = Field(default=1, gt=0, le=20, allow_inf_nan=False)
    atr: float = Field(default=.5, gt=0, le=10, allow_inf_nan=False)


class ATHRules(PlaybookPostures):
    model_config = ConfigDict(extra="forbid")
    weeks: int = Field(default=8, ge=1, le=52)
    near: float = Field(default=2, gt=0, le=20, allow_inf_nan=False)
    stopPct: float = Field(default=3, gt=0, le=30, allow_inf_nan=False)


class OpeningRangeRules(PlaybookPostures):
    model_config = ConfigDict(extra="forbid")
    spread: float = Field(default=3, gt=0, le=100, allow_inf_nan=False)
    minutes: int = Field(default=15, ge=5, le=60, multiple_of=5)


class PlaybookSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lpb: LeaderPullbackRules = Field(default_factory=LeaderPullbackRules)
    bo: BreakoutRules = Field(default_factory=BreakoutRules)
    bor: RetestRules = Field(default_factory=RetestRules)
    ath: ATHRules = Field(default_factory=ATHRules)
    orb: OpeningRangeRules = Field(default_factory=OpeningRangeRules)


class BatchAnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conids: list[int] = Field(min_length=1, max_length=50)


class TrailingStopRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order_type: Literal["TRAIL", "TRAIL LIMIT"] = "TRAIL"
    trail_amount: Money | None = None
    trail_percent: Decimal | None = Field(default=None, gt=0, le=50, allow_inf_nan=False)
    limit_offset: Decimal | None = Field(default=None, ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def _validate_trail(self):
        if (self.trail_amount is None) == (self.trail_percent is None):
            raise ValueError("Provide either trail_amount ($) or trail_percent (%), not both")
        if self.order_type == "TRAIL LIMIT" and self.limit_offset is None:
            raise ValueError("TRAIL LIMIT requires a non-negative limit_offset")
        return self


class PartialTrimRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fraction: Literal["0.25", "0.30", "0.50"]


class AdoptHoldingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stop: Money
    targets: list[Money] = Field(min_length=1, max_length=2)
    horizon: Literal["intraday", "swing"] = "swing"
    playbook: Literal["lpb", "bo", "bor", "ath", "orb"] | None = None


class PlaybookPresetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=60)
    description: str = Field(default="", max_length=200)
    settings: PlaybookSettings


class PlaybookPresetUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=2, max_length=60)
    description: str | None = Field(default=None, max_length=200)
    settings: PlaybookSettings | None = None


class PlaybookPresetResponse(BaseModel):
    id: str
    name: str
    description: str
    settings: PlaybookSettings
    created_at: str
    updated_at: str

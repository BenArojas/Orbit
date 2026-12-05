"""Persistent Phase 2 plan contracts. Decimal values serialize as strings."""
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

Money = Annotated[Decimal, Field(gt=0, allow_inf_nan=False, max_digits=18, decimal_places=8)]
ExecutionStyle = Literal["standard", "adaptive_normal", "adaptive_urgent", "midprice"]


class PlanDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conid: int = Field(gt=0)
    instrument: Literal["stock", "option"] = "stock"
    entry: Money
    trigger: Money | None = None
    stop: Money | None = None
    targets: list[Money] = Field(default_factory=list, max_length=2)
    risk_budget: Money
    horizon: Literal["intraday", "swing"] = "swing"
    entry_expires_at: AwareDatetime | None = None
    playbook: Literal["lpb", "bo", "bor", "ath", "orb"] | None = None
    watching: bool = False
    execution_style: ExecutionStyle = "standard"

    @model_validator(mode="after")
    def price_order(self):
        if self.instrument == "stock":
            if self.stop is None or self.stop >= self.entry:
                raise ValueError("A stock plan requires a positive stop below its worst entry")
            if not self.targets or any(t <= self.entry for t in self.targets) or self.targets != sorted(set(self.targets)):
                raise ValueError("Stock targets must be increasing and above the entry limit")
        elif self.trigger is not None or self.stop is not None or self.targets:
            raise ValueError("Long options are premium-risked limit entries without brackets or automatic targets")
        if self.instrument == "option" and self.execution_style == "midprice":
            raise ValueError("MidPrice orders are supported for stocks/ETFs only, not options")
        if self.trigger is not None and not (self.stop < self.trigger <= self.entry):
            raise ValueError("Breakout trigger must be above the stop and at or below the limit")
        return self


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

from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from models.plan_engine import Money, PlanDraft


class OptionThesis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(min_length=1, max_length=12, pattern=r"^[A-Z0-9.\-]+$")
    direction: Literal["up", "down"]
    trigger: Money
    target: Money
    invalidation: Money
    max_debit: Money
    expected_move_at: AwareDatetime
    min_dte: int = Field(ge=0, le=1095)
    max_dte: int = Field(ge=0, le=1095)

    @field_validator("symbol", mode="before")
    @classmethod
    def normalize_symbol(cls, value):
        return value.strip().upper() if isinstance(value, str) else value

    @model_validator(mode="after")
    def check_levels(self):
        if not (self.invalidation < self.trigger < self.target if self.direction == "up"
                else self.target < self.trigger < self.invalidation):
            raise ValueError("Place the target and invalidation on opposite sides of the trigger for the chosen direction.")
        if self.min_dte > self.max_dte:
            raise ValueError("Minimum days to expiry must be at most the maximum.")
        return self


class OptionSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expiry: str = Field(pattern=r"^\d{8}$")
    long_conid: int = Field(gt=0)
    long_strike: Money
    short_conid: int | None = Field(default=None, gt=0)
    short_strike: Money | None = None

    @model_validator(mode="after")
    def check_legs(self):
        if (self.short_conid is None) != (self.short_strike is None) or self.short_conid == self.long_conid:
            raise ValueError("Select two distinct contracts for a debit vertical.")
        return self


class OptionComparisonRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    thesis: OptionThesis
    selection: OptionSelection | None = None


class ComparisonLeg(BaseModel):
    conid: int
    strike: float
    right: Literal["C", "P"]
    expiry: str
    trading_class: str | None = None
    bid: float
    ask: float
    tick: float
    iv: float
    quoted_at: AwareDatetime


class OptionCandidate(BaseModel):
    long: ComparisonLeg
    short: ComparisonLeg | None = None
    expires_at: AwareDatetime
    priced_at: AwareDatetime
    selection: OptionSelection
    multiplier: Literal[100] = 100


class PayoffPoint(BaseModel):
    spot: float
    pnl: float


class RankedContract(BaseModel):
    candidate: OptionCandidate
    rank: int = 0
    debit: float
    quoted_debit: float
    cost: float
    target_pnl: float
    invalidation_pnl: float
    reward_risk: float
    stressed_target_pnl: float | None
    stressed_invalidation_pnl: float | None
    stressed_ratio: float | None
    stressed_rank: int | None = None
    payoff: list[PayoffPoint]


class OptionComparisonCoverage(BaseModel):
    eligible_expiries: list[str] = Field(default_factory=list)
    checked_expiries: list[str] = Field(default_factory=list)
    checked_contracts: list[OptionSelection] = Field(default_factory=list)
    requested_strikes: int = 0
    usable_legs: int = 0
    considered_structures: int = 0
    unranked_structures: int = 0


class OptionComparisonResult(BaseModel):
    symbol: str
    underlying_conid: int | None = None
    underlying_price: float | None = None
    checked_at: datetime
    valid_until: datetime | None = None
    coverage: OptionComparisonCoverage = Field(default_factory=OptionComparisonCoverage)
    contracts: list[RankedContract] = Field(default_factory=list)
    reason: str | None = None
    draft: PlanDraft | None = None
    assumptions: list[str] = Field(default_factory=list)


class OptionComparisonLevels(BaseModel):
    symbol: str
    underlying_conid: int
    levels: dict[str, float | None]

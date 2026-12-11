from typing import Annotated, ClassVar, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from models.plan_engine import Direction, ExecutionStyle, Money

PriceInput = Annotated[str, StringConstraints(strip_whitespace=True, max_length=32)]


class ChartDraftFields(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: Annotated[str, StringConstraints(strip_whitespace=True, to_upper=True, min_length=1, max_length=30)]
    conid: int = Field(gt=0)
    entry: PriceInput = ""
    stop: PriceInput = ""
    riskBudget: PriceInput = ""
    targets: list[PriceInput] = Field(default_factory=list, max_length=2)
    trigger: PriceInput = ""
    horizon: Literal["swing", "intraday"] = "swing"
    playbook: Literal["lpb", "bo", "bor", "ath", "orb"] | None = None
    watching: bool = False
    entryExpiresAt: AwareDatetime | None = None
    direction: Direction = "long"
    executionStyle: ExecutionStyle = "standard"
    paperOnly: bool = False


class ChartDraftSave(BaseModel):
    model_config = ConfigDict(extra="forbid")
    basedOn: int | None = Field(default=None, ge=1)
    fields: ChartDraftFields


class ChartDraftSize(BaseModel):
    instrument: ClassVar[str] = "stock"
    model_config = ConfigDict(extra="forbid")
    conid: int = Field(gt=0)
    entry: Money
    stop: Money
    riskBudget: Money
    direction: Direction = "long"

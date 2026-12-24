from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from models.agent_comparison import PlaybookId
from models.agent_runtime import ProviderSelection
from models.plan_engine import Money, PlanDraft


class ThesisInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = Field(pattern=r"^[A-Z][A-Z0-9.]{0,9}$")
    risk_budget: Money
    horizon: Literal["intraday", "swing"]


class ThesisParseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    notes: str = Field(min_length=1, max_length=2400, pattern=r"\S")
    default_risk_budget: Money | None = None
    connection: ProviderSelection | None = None


class ParsedThesis(BaseModel):
    status: Literal["parsed", "local_fallback"]
    symbol: str | None = None
    horizon: Literal["intraday", "swing"] | None = None
    risk_budget: str | None = None
    entry_idea: str | None = None
    invalidation_idea: str | None = None
    missing_pieces: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class SetupDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conid: int = Field(gt=0, strict=True)
    playbook_id: PlaybookId | None = None
    risk_budget: Money | None = None


class SetupDraftResponse(BaseModel):
    symbol: str
    conid: int
    draft: PlanDraft
    sizing: dict


class ScreenshotInput(BaseModel):
    symbol: str = Field(pattern=r"^[A-Z][A-Z0-9.]{0,9}$")
    mime: Literal["image/png", "image/jpeg"]
    image: str = Field(min_length=16, max_length=4_000_000, repr=False)
    connection: ProviderSelection | None = None


class ScreenshotEvidence(BaseModel):
    symbol: str | None = None
    timeframe_minutes: Literal[1, 5, 15, 30, 60] | None = None
    candle_at: AwareDatetime | None = None
    price: Money | None = None


class ScreenshotCheck(BaseModel):
    status: Literal["fresh", "stale", "mismatch", "unverified", "unavailable"]
    message: str
    candle_at: AwareDatetime | None = None


class ThesisAlternative(BaseModel):
    name: Literal["Intraday", "Swing", "Options"]
    draft: PlanDraft | None = None
    sizing: dict | None = None
    contract: str | None = None
    reason: str | None = None


class ThesisProposal(BaseModel):
    proposal_id: str | None
    market: dict
    alternatives: list[ThesisAlternative]


class ThesisAcceptance(BaseModel):
    model_config = ConfigDict(extra="forbid")
    proposal_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    accept: Literal[True]

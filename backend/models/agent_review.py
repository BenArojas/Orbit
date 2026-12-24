from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from models.agent_comparison import ComparisonSource, PlaybookId

TargetId = Annotated[str, Field(min_length=1, max_length=128)]
OpaqueRef = Annotated[str, Field(min_length=1, max_length=128)]
Revision = Annotated[int, Field(gt=0, strict=True)]


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    version: Literal["review.v1"] = "review.v1"


class PlanSelection(Selection):
    kind: Literal["plan"]
    plan_id: TargetId
    revision: Revision


class ScenarioSelection(Selection):
    kind: Literal["scenario"]
    scenario_tree_id: TargetId
    revisions: dict[TargetId, Revision] = Field(min_length=1, max_length=7)
    updated_at: TargetId


class SetupSelection(Selection):
    kind: Literal["setup", "chart"]
    conid: int = Field(gt=0, strict=True)
    timeframe: Literal["1min", "5min", "15min", "30min", "1h", "4h", "1d", "1w", "1m"] | None = None
    connection_id: TargetId | None = None
    chart_ref: OpaqueRef | None = None
    include_extended: bool = False
    selected_ref: OpaqueRef | None = None
    peer_refs: list[OpaqueRef] = Field(default_factory=list, max_length=2)
    sector_ref: OpaqueRef | None = None
    snapshot_id: TargetId | None = None
    source: ComparisonSource = "all"
    playbook_id: PlaybookId | None = None

    @model_validator(mode="after")
    def distinct_refs(self):
        if self.selected_ref in self.peer_refs or len(set(self.peer_refs)) != len(self.peer_refs):
            raise ValueError("Duplicate evidence")
        return self


ReviewSelection = Annotated[PlanSelection | ScenarioSelection | SetupSelection, Field(discriminator="kind")]


class ReviewFinding(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    code: str = Field(pattern=r"^[a-z][a-z0-9_]{0,79}$")
    facts: list[str] = Field(default_factory=list, exclude=True)
    title: str
    detail: str
    evidence: list[str] = Field(default_factory=list)
    recheck: str
    severity: Literal["info", "warning", "risk"] = "info"
    field: str | None = None
    node_id: str | None = None


class AgentAlertProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    conid: int = Field(gt=0, strict=True)
    price: float = Field(ge=1e-8, allow_inf_nan=False, strict=True)
    direction: Literal["crosses_above", "crosses_below"]


class AgentDraftProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    conid: int = Field(gt=0, strict=True)
    symbol: str
    playbook: PlaybookId | None = None
    horizon: Literal["intraday", "swing"]
    trigger: str | None = None
    entry: str
    stop: str
    targets: list[str] = Field(min_length=1, max_length=2)


class ReviewSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    status: Literal["ready", "insufficient", "changed", "unavailable"]
    label: str
    findings: list[ReviewFinding] = Field(default_factory=list)
    observed_at: AwareDatetime | None = None
    valid_until: AwareDatetime | None = None
    alert_proposal: AgentAlertProposal | None = None
    draft_proposal: AgentDraftProposal | None = None
    fingerprint: str = Field(default="", exclude=True)
    review_id: str | None = None

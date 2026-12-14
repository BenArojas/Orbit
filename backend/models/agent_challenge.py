"""Strict contracts for Phase 2B setup-comparison challenges."""
from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from models.agent_comparison import (
    CandidateAlias,
    ComparisonFact,
    ComparisonLimitation,
    ComparisonSelection,
    PlaybookId,
    Posture,
)
from models.agent_runtime import ProviderId

CHALLENGE_SCHEMA_VERSION: Literal["comparison.v1"] = "comparison.v1"
CHALLENGE_TASK: Literal["structured_review"] = "structured_review"
MAX_CHALLENGE_BODY_BYTES = 8192

OptionId = Literal["O1", "O2", "O3", "O4"]
ModelChoiceValue = Literal["O1", "O2", "O3", "O4", "abstain"]
ObjectionCode = Literal["peer_sector_stronger", "peer_rs_stronger"]
RecheckCode = Literal[
    "recheck_next_completed_sector_session",
    "recheck_next_published_rs_update",
]
AbstainReason = Literal["no_supported_objection", "model_abstained"]
ChallengeUnavailableCode = Literal[
    "disabled",
    "unsupported_route",
    "evidence_unavailable",
    "key_unavailable",
    "timeout",
    "provider_error",
    "invalid_response",
]

_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_MODEL_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,119}$")


class ExpectedRoute(BaseModel):
    """Caller's expected provider and effective model ID."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    provider: ProviderId
    model: str = Field(min_length=1, max_length=120)

    @field_validator("model")
    @classmethod
    def _validate_model(cls, value: str) -> str:
        if not _MODEL_RE.fullmatch(value):
            raise ValueError("Invalid expected_model syntax")
        return value


class ChallengeRequest(BaseModel):
    """Strict authenticated request to challenge a verified Ideas comparison."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    selection: ComparisonSelection
    expected_provider: ProviderId
    expected_model: str = Field(min_length=1, max_length=120)
    request_id: str = Field(min_length=36, max_length=36)

    @field_validator("expected_model")
    @classmethod
    def _validate_expected_model(cls, value: str) -> str:
        if not _MODEL_RE.fullmatch(value):
            raise ValueError("Invalid expected_model syntax")
        return value

    @field_validator("request_id")
    @classmethod
    def _validate_request_id(cls, value: str) -> str:
        if not _UUID_RE.fullmatch(value):
            raise ValueError("Invalid request_id UUID")
        return value


class ChallengeOption(BaseModel):
    """Server-local permitted objection bound to verified 2A fact IDs."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    option_id: OptionId
    objection_code: ObjectionCode
    selected_alias: Literal["A"] = "A"
    peer_alias: Literal["B", "C"]
    supporting_fact_ids: tuple[str, ...]
    counterpoint_fact_id: str | None = None
    recheck_code: RecheckCode


class ReviewPacketOption(BaseModel):
    """Wire-safe categorical menu item sent in ReviewPacket."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    id: OptionId
    objection: ObjectionCode
    peer: Literal["B", "C"]
    has_counterpoint: bool
    counterpoint_relation: Literal["sector_excess_greater", "rs_greater"] | None = None
    recheck: RecheckCode


class ReviewPacket(BaseModel):
    """Minimal categorical outbound payload; contains zero symbols, values, sources, or refs."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal["comparison.v1"] = CHALLENGE_SCHEMA_VERSION
    candidate_aliases: tuple[CandidateAlias, ...]
    facts: tuple[ComparisonFact, ...]
    limitations: tuple[ComparisonLimitation, ...]
    options: tuple[ReviewPacketOption, ...] = Field(min_length=1, max_length=4)
    playbook_id: PlaybookId | None = None
    posture: Posture | None = None


class ModelChoice(BaseModel):
    """Strict model response choosing one offered option ID or abstaining."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    choice: ModelChoiceValue


class VerifiedFinding(BaseModel):
    """Locally reconstructed verified objection, counterpoint, recheck, and limitations."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    objection_code: ObjectionCode
    selected_alias: Literal["A"] = "A"
    peer_alias: Literal["B", "C"]
    supporting_fact_ids: tuple[str, ...]
    counterpoint_fact_id: str | None = None
    recheck_code: RecheckCode
    limitations: tuple[ComparisonLimitation, ...]


class ChallengeReviewedReply(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    request_id: str
    status: Literal["reviewed"] = "reviewed"
    finding: VerifiedFinding
    valid_until: str


class ChallengeAbstainedReply(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    request_id: str
    status: Literal["abstained"] = "abstained"
    reason: AbstainReason
    limitations: tuple[ComparisonLimitation, ...] = ()


class ChallengeChangedReply(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    request_id: str
    status: Literal["changed"] = "changed"


class ChallengeUnavailableReply(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    request_id: str
    status: Literal["unavailable"] = "unavailable"
    code: ChallengeUnavailableCode


ChallengeReply = Annotated[
    ChallengeReviewedReply
    | ChallengeAbstainedReply
    | ChallengeChangedReply
    | ChallengeUnavailableReply,
    Field(discriminator="status"),
]

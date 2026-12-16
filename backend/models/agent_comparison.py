"""Strict selection, immutable snapshot, fact, and result contracts for Phase 2A comparison evidence."""
from __future__ import annotations

import math
import re
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from models.discovery import FilterState

SCHEMA_VERSION: Literal["2a.v1"] = "2a.v1"

ComparisonSource = Literal["all", "broker", "leaders", "watchlists"]
PlaybookId = Literal["lpb", "bo", "bor", "ath", "orb"]
Posture = Literal["healthy", "selective", "defensive"]
CandidateAlias = Literal["A", "B", "C"]

FactRelation = Literal[
    "playbook_verified",
    "sector_excess_greater",
    "sector_excess_equal",
    "sector_excess_unavailable",
    "rs_greater",
    "rs_equal",
    "rs_unavailable",
]

LimitationCode = Literal[
    "sector_strip_omitted",
    "sector_mapping_missing",
    "sector_observation_missing",
    "rs_snapshot_unavailable",
    "rs_value_missing",
]

UnavailableReason = Literal[
    "invalid_selection",
    "evidence_unavailable",
    "evidence_changed",
    "incompatible_evidence",
    "insufficient_coverage",
]

AllowedRuleName = Literal[
    "market_posture",
    "published_rs",
    "above_sma_50",
    "above_sma_200",
    "sma_50_above_200",
    "weekly_ema_zone_percent",
    "close_above_prior_high",
    "base_days",
    "base_range_percent",
    "close_above_base_high",
    "break_volume_ratio",
    "stop_distance_percent",
    "verified_recent_breakout",
    "retest_distance_percent",
    "daily_close_holds_level",
    "verified_ath_history",
    "new_high_within_weeks",
    "daily_close_holds_old_ath",
    "news_or_earnings_gap",
    "opening_high_set",
    "close_above_opening_high",
    "above_session_vwap",
    "spread_cents",
]

_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_ROW_REF_RE = re.compile(r"^ev_[A-Za-z0-9_-]{22,86}$")
_SECTOR_REF_RE = re.compile(r"^sr_[A-Za-z0-9_-]{22,86}$")


def _check_finite_opt(value: float | None, field_name: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not math.isfinite(float(value)):
        raise ValueError(f"{field_name} must be finite")
    return float(value)


class ComparisonSelection(BaseModel):
    """Strict server-side selector for an explicit Ideas comparison."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    connection_id: str = Field(min_length=1, max_length=128)
    selected_ref: str = Field(min_length=25, max_length=90)
    peer_refs: tuple[str, ...] = Field(min_length=1, max_length=2)
    sector_ref: str | None = Field(default=None, min_length=25, max_length=90)
    snapshot_id: str | None = Field(default=None, min_length=1, max_length=128)
    source: ComparisonSource
    playbook_id: PlaybookId

    @field_validator("connection_id")
    @classmethod
    def _validate_connection_id(cls, value: str) -> str:
        if not _ID_RE.fullmatch(value):
            raise ValueError("Invalid connection_id syntax")
        return value

    @field_validator("snapshot_id")
    @classmethod
    def _validate_snapshot_id(cls, value: str | None) -> str | None:
        if value is not None and not _ID_RE.fullmatch(value):
            raise ValueError("Invalid snapshot_id syntax")
        return value

    @field_validator("selected_ref")
    @classmethod
    def _validate_selected_ref(cls, value: str) -> str:
        if not _ROW_REF_RE.fullmatch(value):
            raise ValueError("Invalid row evidence_ref syntax")
        return value

    @field_validator("peer_refs", mode="before")
    @classmethod
    def _freeze_refs(cls, values):
        return tuple(values) if isinstance(values, list) else values

    @field_validator("peer_refs")
    @classmethod
    def _validate_peer_refs(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        for item in values:
            if not _ROW_REF_RE.fullmatch(item):
                raise ValueError("Invalid peer evidence_ref syntax")
        if len(set(values)) != len(values):
            raise ValueError("Duplicate peer_refs are not allowed")
        return values

    @field_validator("sector_ref")
    @classmethod
    def _validate_sector_ref(cls, value: str | None) -> str | None:
        if value is not None and not _SECTOR_REF_RE.fullmatch(value):
            raise ValueError("Invalid sector_ref syntax")
        return value

    @model_validator(mode="after")
    def _reject_selected_in_peers(self) -> ComparisonSelection:
        if self.selected_ref in self.peer_refs:
            raise ValueError("selected_ref must not also appear in peer_refs")
        return self


class SourceMembership(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    broker: bool = False
    leaders: bool = False
    watchlists: bool = False


class SetupEvidenceSelection(ComparisonSelection):
    peer_refs: tuple[str, ...] = Field(max_length=2)


class FilterScopeSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    min_price: float
    min_avg_dollar_volume: float
    min_daily_swing_pct: float
    max_daily_swing_pct: float | None = None
    limit: int


class VerifiedRuleObservation(BaseModel):
    """Fixed-allowlist structural rule observation; excludes arbitrary catalyst strings."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    rule: AllowedRuleName
    passed: Literal[True] = True
    coverage: Literal["known"] = "known"
    numeric_value: float | None = None
    threshold: float | None = None
    observation_date: date | None = None

    @field_validator("numeric_value")
    @classmethod
    def _finite_numeric(cls, value: float | None) -> float | None:
        return _check_finite_opt(value, "numeric_value")


class VerifiedPlaybookRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    playbook_id: PlaybookId
    rules: tuple[VerifiedRuleObservation, ...]


class SetupRuleObservation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    rule: AllowedRuleName
    state: Literal["passed", "failed", "missing"]


class SetupPlaybookObservation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    playbook_id: PlaybookId
    rules: tuple[SetupRuleObservation, ...] = Field(max_length=7)
    level: float | None = Field(default=None, gt=0, allow_inf_nan=False)


class RegistryScopeGuard(BaseModel):
    """In-memory connection and account scope guard; never persisted or returned."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    connection_id: str
    account_guard_hash: str


class RowEvidenceRecord(BaseModel):
    """Immutable server-local row record retained in ComparisonRegistry."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    evidence_ref: str
    connection_id: str
    generation: int
    conid: int
    symbol: str
    sector_etf: str | None = None
    sector_source: str | None = None
    rs_percentile: float | None = None
    filter_state: FilterState
    filter_scope: FilterScopeSnapshot | None = None
    snapshot_id: str | None = None
    broker_preset: str | None = None
    sources: SourceMembership
    scan_session: str
    daily_as_of: str | None = None
    intraday_as_of: str | None = None
    posture: Posture | None = None
    assessment_session: str | None = None
    rules_revision: str
    leader_revision: str | None = None
    verified_playbooks: tuple[VerifiedPlaybookRecord, ...] = ()
    setup_playbooks: tuple[SetupPlaybookObservation, ...] = Field(default=(), max_length=5)
    valid_until_utc: datetime
    valid_until_mono: float
    orb_spread_valid_until_utc: datetime | None = None
    orb_spread_valid_until_mono: float | None = None
    content_digest: str
    sequence: int


class SectorObservationRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    symbol: str
    rs_1w: float | None = None
    session_date: str | None = None
    coverage: Literal["available", "missing"]


class SectorStripRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    sector_ref: str
    connection_id: str
    generation: int
    session_date: str
    observations: tuple[SectorObservationRecord, ...]
    valid_until_utc: datetime
    valid_until_mono: float
    content_digest: str
    sequence: int


class BoardScopeRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    connection_id: str
    generation: int
    preset_id: str
    filter_scope: FilterScopeSnapshot
    snapshot_id: str
    state: Literal["fresh", "partial"]
    served_conids: tuple[int, ...]
    served_symbols: tuple[tuple[int, str], ...]
    source_as_of: str
    fetched_mono: float
    sequence: int


class ResolvedEvidence(BaseModel):
    """Result of registry reference lookup before pure domain snapshot construction."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    ok: bool
    reason: UnavailableReason | None = None
    rows: tuple[RowEvidenceRecord, ...] = ()
    sector_strip: SectorStripRecord | None = None
    effective_filter_scope: FilterScopeSnapshot | None = None
    broker_preset: str | None = None
    valid_until_utc: datetime | None = None


class SnapshotCandidate(BaseModel):
    """Immutable local projection of one candidate in a verified comparison."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    alias: CandidateAlias
    conid: int
    symbol: str
    sector_etf: str | None = None
    sector_source: str | None = None
    sector_excess_1w: float | None = None
    rs_percentile: float | None = None
    filter_state: FilterState
    sources: SourceMembership
    daily_as_of: str
    intraday_as_of: str | None = None
    scan_session: str
    verified_playbook: VerifiedPlaybookRecord


class ComparisonScopeSnapshot(BaseModel):
    """Immutable verified scope metadata for a local ComparisonSnapshot."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    connection_id: str
    generation: int
    source: ComparisonSource
    effective_source: ComparisonSource
    playbook_id: PlaybookId
    posture: Posture
    assessment_session: str
    scan_session: str
    daily_as_of: str
    intraday_as_of: str | None = None
    rules_revision: str
    leader_revision: str | None = None
    rs_available: bool = False
    sector_strip_present: bool = False
    sector_session: str | None = None
    filter_scope: FilterScopeSnapshot | None = None
    broker_preset: str | None = None
    valid_until: str


class ComparisonSnapshot(BaseModel):
    """Frozen, server-local comparison projection."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal["2a.v1"] = SCHEMA_VERSION
    scope: ComparisonScopeSnapshot
    candidates: tuple[SnapshotCandidate, ...]


class ComparisonFact(BaseModel):
    """Tiny categorical fact with deterministic ID and closed relation enum."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    fact_id: str
    relation: FactRelation
    subject: CandidateAlias
    peer: CandidateAlias | None = None


class ComparisonLimitation(BaseModel):
    """Closed-enum coverage limitation explaining omitted or partial factors."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    code: LimitationCode
    alias: CandidateAlias | None = None


class CategoricalProjection(BaseModel):
    """Categorical-only projection; contains zero raw metrics, symbols, refs, or personal text."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal["2a.v1"] = SCHEMA_VERSION
    playbook_id: PlaybookId
    posture: Posture
    source: ComparisonSource
    candidate_aliases: tuple[CandidateAlias, ...]
    facts: tuple[ComparisonFact, ...]
    limitations: tuple[ComparisonLimitation, ...]


class ComparisonReadyResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    status: Literal["ready"] = "ready"
    snapshot: ComparisonSnapshot
    comparison_key: str
    valid_until: str
    facts: tuple[ComparisonFact, ...]
    limitations: tuple[ComparisonLimitation, ...]
    projection: CategoricalProjection


class ComparisonUnavailableResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    status: Literal["unavailable"] = "unavailable"
    reason: UnavailableReason


ComparisonResult = Annotated[
    ComparisonReadyResult | ComparisonUnavailableResult,
    Field(discriminator="status"),
]

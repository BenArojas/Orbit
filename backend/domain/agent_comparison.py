"""Pure domain logic for Phase 2A comparison snapshots, verifiable facts, and semantic identity."""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from typing import Iterable

from models.agent_comparison import (
    SCHEMA_VERSION,
    CandidateAlias,
    CategoricalProjection,
    ComparisonFact,
    ComparisonLimitation,
    ComparisonScopeSnapshot,
    ComparisonSelection,
    ComparisonSnapshot,
    FilterScopeSnapshot,
    PlaybookId,
    Posture,
    RowEvidenceRecord,
    SectorStripRecord,
    SnapshotCandidate,
    UnavailableReason,
    VerifiedPlaybookRecord,
)

_ALIASES: tuple[CandidateAlias, ...] = ("A", "B", "C")
_COMPARABLE_RELATIONS = frozenset({
    "sector_excess_greater",
    "sector_excess_equal",
    "rs_greater",
    "rs_equal",
})


class ComparisonDomainError(ValueError):
    """Typed pure-domain rejection mapped to a stable UnavailableReason."""

    def __init__(self, reason: UnavailableReason, detail: str = "") -> None:
        super().__init__(detail or reason)
        self.reason: UnavailableReason = reason


@dataclass(frozen=True)
class ResolutionScopeInput:
    """Verified local runtime context supplied to pure snapshot construction."""

    connection_id: str
    generation: int
    posture: Posture
    assessment_session: str
    rules_revision: str
    allowed_postures: tuple[Posture, ...]
    rs_available: bool
    leader_revision: str | None = None
    rs_ratings: tuple[tuple[int, float], ...] = ()
    effective_filter_scope: FilterScopeSnapshot | None = None
    broker_preset: str | None = None
    earliest_valid_until: datetime | None = None


def _parse_iso_date(raw: str | None) -> date | None:
    if not raw or len(raw) != 10:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


def _finite(val: float | None) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    num = float(val)
    return num if math.isfinite(num) else None


def _find_verified_playbook(
    row: RowEvidenceRecord, playbook_id: PlaybookId
) -> VerifiedPlaybookRecord | None:
    for item in row.verified_playbooks:
        if item.playbook_id == playbook_id:
            return item
    return None


def _validate_rows_and_windows(
    selection: ComparisonSelection,
    rows: tuple[RowEvidenceRecord, ...],
    scope: ResolutionScopeInput,
    now: datetime,
) -> tuple[str, str, str | None]:
    if len(rows) < 2 or len(rows) > 3:
        raise ComparisonDomainError("invalid_selection")
    if len({r.conid for r in rows}) != len(rows):
        raise ComparisonDomainError("invalid_selection")
    if scope.posture not in scope.allowed_postures:
        raise ComparisonDomainError("incompatible_evidence")
    first = rows[0]
    scan_d = _parse_iso_date(first.scan_session)
    daily_d = _parse_iso_date(first.daily_as_of)
    assess_d = _parse_iso_date(scope.assessment_session)
    if not scan_d or not daily_d or not assess_d or daily_d > scan_d or daily_d != assess_d:
        raise ComparisonDomainError("incompatible_evidence")
    for row in rows:
        if row.valid_until_utc <= now:
            raise ComparisonDomainError("evidence_unavailable")
        if (
            row.connection_id != scope.connection_id
            or row.generation != scope.generation
            or row.scan_session != first.scan_session
            or row.daily_as_of != first.daily_as_of
            or row.posture != scope.posture
            or row.assessment_session != scope.assessment_session
            or row.rules_revision != scope.rules_revision
        ):
            raise ComparisonDomainError("incompatible_evidence")
        if _find_verified_playbook(row, selection.playbook_id) is None:
            raise ComparisonDomainError("incompatible_evidence")
    intraday = _validate_orb_window(selection.playbook_id, rows, now)
    return first.scan_session, first.daily_as_of, intraday


def _validate_orb_window(
    playbook_id: PlaybookId, rows: tuple[RowEvidenceRecord, ...], now: datetime
) -> str | None:
    if playbook_id != "orb":
        return None
    cutoffs = {r.intraday_as_of for r in rows}
    if len(cutoffs) != 1 or None in cutoffs:
        raise ComparisonDomainError("incompatible_evidence")
    try:
        at = datetime.fromisoformat(rows[0].intraday_as_of or "")
    except ValueError:
        raise ComparisonDomainError("incompatible_evidence") from None
    if (at.tzinfo is None or at + timedelta(minutes=5) > now
            or at.astimezone(ZoneInfo("America/New_York")).date().isoformat() != rows[0].scan_session):
        raise ComparisonDomainError("incompatible_evidence")
    for row in rows:
        if row.orb_spread_valid_until_utc is None or row.orb_spread_valid_until_utc <= now:
            raise ComparisonDomainError("evidence_unavailable")
    return next(iter(cutoffs))


def _sector_map(
    sectors: SectorStripRecord | None, daily_as_of: str, now: datetime
) -> dict[str, float | None]:
    if sectors is None:
        return {}
    if sectors.valid_until_utc <= now:
        raise ComparisonDomainError("evidence_unavailable")
    if sectors.session_date != daily_as_of:
        raise ComparisonDomainError("incompatible_evidence")
    out: dict[str, float | None] = {}
    for obs in sectors.observations:
        if obs.coverage == "available" and obs.session_date == daily_as_of:
            val = _finite(obs.rs_1w)
            if val is not None:
                out[obs.symbol] = val
    return out


def _resolve_rs_values(
    selection: ComparisonSelection,
    rows: tuple[RowEvidenceRecord, ...],
    scope: ResolutionScopeInput,
) -> tuple[bool, str | None, dict[int, float | None]]:
    rs_required = selection.playbook_id in ("lpb", "ath") or selection.source == "leaders"
    ratings_map = dict(scope.rs_ratings)
    consistent = (
        scope.rs_available
        and scope.leader_revision is not None
        and all(r.leader_revision == scope.leader_revision for r in rows)
        and all(
            (r.rs_percentile is None and ratings_map.get(r.conid) is None)
            or (
                r.rs_percentile is not None
                and ratings_map.get(r.conid) is not None
                and math.isclose(r.rs_percentile, ratings_map[r.conid], rel_tol=0.0, abs_tol=1e-9)
            )
            for r in rows
        )
    )
    if not consistent:
        if rs_required:
            raise ComparisonDomainError("incompatible_evidence")
        return False, None, {r.conid: None for r in rows}
    if rs_required and any(_finite(r.rs_percentile) is None for r in rows):
        raise ComparisonDomainError("incompatible_evidence")
    return True, scope.leader_revision, {r.conid: _finite(r.rs_percentile) for r in rows}


def _earliest_deadline(
    selection: ComparisonSelection,
    rows: tuple[RowEvidenceRecord, ...],
    sectors: SectorStripRecord | None,
    scope: ResolutionScopeInput,
) -> datetime:
    deadlines: list[datetime] = [r.valid_until_utc for r in rows]
    if sectors is not None:
        deadlines.append(sectors.valid_until_utc)
    if scope.earliest_valid_until is not None:
        deadlines.append(scope.earliest_valid_until)
    if selection.playbook_id == "orb":
        for row in rows:
            if row.orb_spread_valid_until_utc is not None:
                deadlines.append(row.orb_spread_valid_until_utc)
    return min(deadlines).astimezone(timezone.utc)


def _project_candidates(
    selection: ComparisonSelection,
    rows: tuple[RowEvidenceRecord, ...],
    sector_values: dict[str, float | None],
    sectors_present: bool,
    rs_values: dict[int, float | None],
    dates: tuple[str, str, str | None],
) -> tuple[SnapshotCandidate, ...]:
    scan_session, daily_as_of, intraday_as_of = dates
    out: list[SnapshotCandidate] = []
    for alias, row in zip(_ALIASES, rows):
        playbook = _find_verified_playbook(row, selection.playbook_id)
        assert playbook is not None
        excess = sector_values.get(row.sector_etf) if (sectors_present and row.sector_etf) else None
        out.append(SnapshotCandidate(
            alias=alias, conid=row.conid, symbol=row.symbol,
            sector_etf=row.sector_etf, sector_source=row.sector_source,
            sector_excess_1w=excess, rs_percentile=rs_values.get(row.conid),
            filter_state=row.filter_state, sources=row.sources,
            daily_as_of=daily_as_of, intraday_as_of=intraday_as_of,
            scan_session=scan_session, verified_playbook=playbook,
        ))
    return tuple(out)


def build_snapshot(
    selection: ComparisonSelection,
    rows: tuple[RowEvidenceRecord, ...] | list[RowEvidenceRecord],
    sectors: SectorStripRecord | None,
    scope: ResolutionScopeInput,
    now: datetime,
) -> ComparisonSnapshot:
    """Verify comparable evidence and assemble an immutable ComparisonSnapshot."""
    row_tuple = tuple(rows)
    dates = _validate_rows_and_windows(selection, row_tuple, scope, now)
    scan_session, daily_as_of, intraday_as_of = dates
    sector_values = _sector_map(sectors, daily_as_of, now)
    rs_ok, leader_rev, rs_values = _resolve_rs_values(selection, row_tuple, scope)
    deadline = _earliest_deadline(selection, row_tuple, sectors, scope)
    candidates = _project_candidates(selection, row_tuple, sector_values, sectors is not None, rs_values, dates)
    snap_scope = ComparisonScopeSnapshot(
        connection_id=scope.connection_id, generation=scope.generation,
        source=selection.source, effective_source=selection.source,
        playbook_id=selection.playbook_id, posture=scope.posture,
        assessment_session=scope.assessment_session, scan_session=scan_session,
        daily_as_of=daily_as_of, intraday_as_of=intraday_as_of,
        rules_revision=scope.rules_revision, leader_revision=leader_rev,
        rs_available=rs_ok, sector_strip_present=sectors is not None,
        sector_session=sectors.session_date if sectors is not None else None,
        filter_scope=scope.effective_filter_scope, broker_preset=scope.broker_preset, valid_until=deadline.isoformat(),
    )
    return ComparisonSnapshot(scope=snap_scope, candidates=candidates)


def _ordered_pairs(candidates: tuple[SnapshotCandidate, ...]) -> list[tuple[SnapshotCandidate, SnapshotCandidate]]:
    pairs: list[tuple[SnapshotCandidate, SnapshotCandidate]] = []
    for i in range(len(candidates)):
        for j in range(i + 1, len(candidates)):
            pairs.append((candidates[i], candidates[j]))
    return pairs


def _pairwise_fact(
    left: SnapshotCandidate,
    right: SnapshotCandidate,
    left_val: float,
    right_val: float,
    greater_rel: str,
    equal_rel: str,
) -> ComparisonFact:
    if left_val > right_val:
        return ComparisonFact(
            fact_id=f"{greater_rel}:{left.alias}:{right.alias}",
            relation=greater_rel,  # type: ignore[arg-type]
            subject=left.alias,
            peer=right.alias,
        )
    if right_val > left_val:
        return ComparisonFact(
            fact_id=f"{greater_rel}:{right.alias}:{left.alias}",
            relation=greater_rel,  # type: ignore[arg-type]
            subject=right.alias,
            peer=left.alias,
        )
    return ComparisonFact(
        fact_id=f"{equal_rel}:{left.alias}:{right.alias}",
        relation=equal_rel,  # type: ignore[arg-type]
        subject=left.alias,
        peer=right.alias,
    )


def _factor_facts(
    candidates: tuple[SnapshotCandidate, ...],
    pairs: list[tuple[SnapshotCandidate, SnapshotCandidate]],
    attr: str,
    rels: tuple[str, str, str],
) -> list[ComparisonFact]:
    greater_rel, equal_rel, unavail_rel = rels
    out: list[ComparisonFact] = []
    for left, right in pairs:
        lv, rv = getattr(left, attr), getattr(right, attr)
        if lv is not None and rv is not None:
            out.append(_pairwise_fact(left, right, lv, rv, greater_rel, equal_rel))
    for cand in candidates:
        if getattr(cand, attr) is None:
            out.append(ComparisonFact(
                fact_id=f"{unavail_rel}:{cand.alias}",
                relation=unavail_rel,  # type: ignore[arg-type]
                subject=cand.alias,
            ))
    return out


def build_facts(snapshot: ComparisonSnapshot) -> tuple[ComparisonFact, ...]:
    """Derive deterministic, bounded, directional categorical facts from a verified snapshot."""
    facts: list[ComparisonFact] = [
        ComparisonFact(fact_id=f"playbook_verified:{c.alias}", relation="playbook_verified", subject=c.alias)
        for c in snapshot.candidates
    ]
    pairs = _ordered_pairs(snapshot.candidates)
    if snapshot.scope.sector_strip_present:
        facts.extend(_factor_facts(
            snapshot.candidates, pairs, "sector_excess_1w",
            ("sector_excess_greater", "sector_excess_equal", "sector_excess_unavailable"),
        ))
    if snapshot.scope.rs_available:
        facts.extend(_factor_facts(
            snapshot.candidates, pairs, "rs_percentile",
            ("rs_greater", "rs_equal", "rs_unavailable"),
        ))
    return tuple(facts)


def build_limitations(snapshot: ComparisonSnapshot) -> tuple[ComparisonLimitation, ...]:
    """Derive deterministic closed-enum coverage limitations for a verified snapshot."""
    limitations: list[ComparisonLimitation] = []
    if not snapshot.scope.sector_strip_present:
        limitations.append(ComparisonLimitation(code="sector_strip_omitted"))
    else:
        for cand in snapshot.candidates:
            if not cand.sector_etf:
                limitations.append(ComparisonLimitation(code="sector_mapping_missing", alias=cand.alias))
            elif cand.sector_excess_1w is None:
                limitations.append(ComparisonLimitation(code="sector_observation_missing", alias=cand.alias))

    if not snapshot.scope.rs_available:
        limitations.append(ComparisonLimitation(code="rs_snapshot_unavailable"))
    else:
        for cand in snapshot.candidates:
            if cand.rs_percentile is None:
                limitations.append(ComparisonLimitation(code="rs_value_missing", alias=cand.alias))

    return tuple(limitations)


def has_comparable_selected_factor(facts: Iterable[ComparisonFact]) -> bool:
    """Require at least one comparable factor involving selected candidate A against a peer."""
    return any(
        fact.relation in _COMPARABLE_RELATIONS and (fact.subject == "A" or fact.peer == "A")
        for fact in facts
    )


def build_projection(
    snapshot: ComparisonSnapshot,
    facts: tuple[ComparisonFact, ...],
    limitations: tuple[ComparisonLimitation, ...],
) -> CategoricalProjection:
    """Construct the tiny categorical-only projection with zero raw metrics or identifiers."""
    return CategoricalProjection(
        schema_version=SCHEMA_VERSION,
        playbook_id=snapshot.scope.playbook_id,
        posture=snapshot.scope.posture,
        source=snapshot.scope.effective_source,
        candidate_aliases=tuple(c.alias for c in snapshot.candidates),
        facts=facts,
        limitations=limitations,
    )


def _candidate_key_dict(c: SnapshotCandidate) -> dict:
    return {
        "alias": c.alias, "conid": c.conid, "symbol": c.symbol,
        "sector_source": c.sector_source, "sector_etf": c.sector_etf, "sector_excess_1w": c.sector_excess_1w,
        "rs_percentile": c.rs_percentile, "filter_state": c.filter_state,
        "sources": c.sources.model_dump(mode="json"),
        "verified_playbook": c.verified_playbook.model_dump(mode="json"),
    }


def comparison_key(snapshot: ComparisonSnapshot) -> str:
    """Versioned canonical semantic identity excluding tokens, snapshot rotation, and timers."""
    sc = snapshot.scope
    facts = build_facts(snapshot)
    limitations = build_limitations(snapshot)
    payload = {
        "schema_version": snapshot.schema_version, "connection_id": sc.connection_id,
        "generation": sc.generation, "effective_source": sc.effective_source,
        "broker_preset": sc.broker_preset,
        "filter_scope": sc.filter_scope.model_dump(mode="json") if sc.filter_scope else None,
        "playbook_id": sc.playbook_id, "rules_revision": sc.rules_revision,
        "posture": sc.posture, "assessment_session": sc.assessment_session,
        "scan_session": sc.scan_session, "daily_as_of": sc.daily_as_of,
        "intraday_as_of": sc.intraday_as_of, "sector_strip_present": sc.sector_strip_present,
        "sector_session": sc.sector_session, "rs_available": sc.rs_available,
        "leader_revision": sc.leader_revision,
        "candidates": [_candidate_key_dict(c) for c in snapshot.candidates],
        "facts": [f.model_dump(mode="json") for f in facts],
        "limitations": [lim.model_dump(mode="json") for lim in limitations],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return f"cmp:v1:{hashlib.sha256(encoded).hexdigest()}"

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from domain.agent_comparison import ComparisonDomainError, ResolutionScopeInput, _sector_map
from domain.agent_setup_review import SetupReviewEvidence, derive_draft_proposal, evaluate_setup
from models.agent_comparison import (
    ComparisonReadyResult,
    RegistryScopeGuard,
    ResolvedEvidence,
    RowEvidenceRecord,
    SetupEvidenceSelection,
)
from models.agent_review import AgentAlertProposal, ReviewFinding, ReviewSnapshot, SetupSelection
from services.agent_chart_review import chart_review
from services.agent_comparison import (
    _assemble_ready_result,
    _extract_rs_state,
    _load_playbook_settings,
    _load_watchlist_conids,
    _needs_watchlist_check,
    _peek_assessment_state,
)
from services.comparison_registry import ComparisonRegistry, extract_scope_guard
from services.discovery_evidence import _price_obs_from_pool, _rules_revision
from services.session_clock_cache import cached_session_bounds

_NY = ZoneInfo("America/New_York")
Unresolved = Literal["insufficient", "changed", "unavailable"]


@dataclass(frozen=True)
class _SetupRecords:
    guard: RegistryScopeGuard
    resolved: ResolvedEvidence
    scope: ResolutionScopeInput
    now: datetime
    mono: float


def _unresolved(selection: SetupSelection, status: Unresolved) -> ReviewSnapshot:
    code, title, detail = {
        "insufficient": (
            "setup_evidence_missing", "Waiting on market data",
            "Completed-bar data for this ticker has not loaded yet.",
        ),
        "changed": (
            "setup_evidence_changed", "Setup data updated",
            "The selected ticker, account connection, or playbook settings changed.",
        ),
        "unavailable": (
            "setup_evidence_unavailable", "Setup data needs a refresh",
            "This ticker's scan snapshot expired or left the active filter.",
        ),
    }[status]
    return ReviewSnapshot(
        status=status, label="Chart review" if selection.kind == "chart" else "Setup review",
        findings=[ReviewFinding(
            code=code, title=title, detail=detail, recheck="Click Refresh to re-evaluate current market data.",
        )],
    )


def _selection_refs(selection: SetupSelection) -> SetupEvidenceSelection:
    return SetupEvidenceSelection(
        connection_id=selection.connection_id,
        selected_ref=selection.selected_ref,
        peer_refs=tuple(selection.peer_refs),
        sector_ref=selection.sector_ref,
        snapshot_id=selection.snapshot_id,
        source=selection.source,
        playbook_id=selection.playbook_id or "bor",
    )


def _resolve_registry_evidence(registry, refs, conid, guard, now, adapter, rs_members, watchlists, inspect_filtered):
    scanner = getattr(adapter, "_market_scanner", None)
    if refs.peer_refs:
        return registry.resolve(
            refs, guard, now, scanner=scanner, rs_conids=rs_members,
            watchlist_conids=watchlists, require_fresh_spread=False, allow_filtered_review=inspect_filtered,
        )
    return registry.resolve_single_setup(
        refs, conid, guard, now, scanner=scanner, rs_conids=rs_members,
        watchlist_conids=watchlists, allow_filtered_review=inspect_filtered,
    )


async def _resolve_records(
    refs: SetupEvidenceSelection, conid: int, *, adapter: Any, db: Any, rs: Any, assessment: Any, inspect_filtered: bool,
) -> _SetupRecords | Unresolved:
    registry: ComparisonRegistry | None = getattr(getattr(adapter, "_discovery_evidence", None), "comparisons", None)
    if registry is None:
        return "unavailable"
    guard = extract_scope_guard(adapter)
    registry.observe_scope(guard)
    if guard is None or guard.connection_id != refs.connection_id:
        return "changed"
    generation = registry.generation
    try:
        need_wl = _needs_watchlist_check(refs, registry) or (not refs.peer_refs and refs.source in ("watchlists", "all"))
        watchlists = await _load_watchlist_conids(db) if need_wl else set()
        settings = await _load_playbook_settings(db)
        rs_available, leader_revision, rs_values, rs_members = _extract_rs_state(rs)
        posture = _peek_assessment_state(assessment)
    except (ValueError, TypeError, KeyError, AttributeError):
        return "unavailable"
    registry.observe_scope(extract_scope_guard(adapter))
    if registry.generation != generation:
        return "changed"
    if posture is None:
        return "insufficient"
    now = registry._now_utc().astimezone(timezone.utc)
    resolved = _resolve_registry_evidence(registry, refs, conid, guard, now, adapter, rs_members, watchlists, inspect_filtered)
    if not resolved.ok:
        return "unavailable"
    scope = ResolutionScopeInput(
        connection_id=guard.connection_id, generation=generation, posture=posture[0], assessment_session=posture[1],
        rules_revision=_rules_revision(settings), allowed_postures=tuple(getattr(settings, refs.playbook_id).postures),
        rs_available=rs_available, leader_revision=leader_revision, rs_ratings=tuple(sorted(rs_values.items())),
        effective_filter_scope=resolved.effective_filter_scope, broker_preset=resolved.broker_preset,
        earliest_valid_until=resolved.valid_until_utc,
    )
    return _SetupRecords(guard, resolved, scope, now, registry._mono())


def _current_row(row: RowEvidenceRecord, scope: ResolutionScopeInput) -> bool:
    return (
        row.connection_id == scope.connection_id and row.generation == scope.generation
        and row.rules_revision == scope.rules_revision and row.posture == scope.posture
        and row.assessment_session == scope.assessment_session and row.daily_as_of == scope.assessment_session
    )


def _chart_observed(row: RowEvidenceRecord, timeframe: str | None, now: datetime) -> datetime | None:
    try:
        if timeframe == "1d" and row.daily_as_of:
            day = datetime.fromisoformat(f"{row.daily_as_of}T12:00:00+00:00")
            bounds = cached_session_bounds(day)
            return bounds[1] if bounds and bounds[1] <= now else None
        if timeframe == "5min" and row.intraday_as_of:
            start = datetime.fromisoformat(row.intraday_as_of)
            if start.tzinfo is None or start.astimezone(_NY).date().isoformat() != row.scan_session:
                return None
            bounds = cached_session_bounds(start)
            close = start + timedelta(minutes=5)
            return close if bounds and bounds[0] <= start < close <= min(now, bounds[1]) else None
    except ValueError:
        return None
    return None


def _live_rs(row: RowEvidenceRecord, scope: ResolutionScopeInput) -> float | None:
    if not scope.rs_available or row.leader_revision != scope.leader_revision:
        return None
    rating = dict(scope.rs_ratings).get(row.conid)
    if rating is None or row.rs_percentile is None:
        return None
    return rating if math.isclose(row.rs_percentile, rating, rel_tol=0.0, abs_tol=1e-9) else None


def _spread_current(row: RowEvidenceRecord, records: _SetupRecords) -> bool:
    return (
        row.orb_spread_valid_until_utc is not None and records.now < row.orb_spread_valid_until_utc
        and row.orb_spread_valid_until_mono is not None and records.mono < row.orb_spread_valid_until_mono
    )


def _comparison(
    refs: SetupEvidenceSelection, records: _SetupRecords, playbook_available: bool,
) -> ComparisonReadyResult | None:
    if not (refs.peer_refs and playbook_available):
        return None
    if refs.playbook_id == "orb" and not all(_spread_current(row, records) for row in records.resolved.rows):
        return None
    result = _assemble_ready_result(refs, records.resolved, records.scope, records.now)
    return result if result.status == "ready" else None


def _evaluation(
    selection: SetupSelection, refs: SetupEvidenceSelection, records: _SetupRecords, adapter: Any,
) -> SetupReviewEvidence:
    row = records.resolved.rows[0]
    sector_values = _sector_map(records.resolved.sector_strip, records.scope.assessment_session, records.now)
    spread_expired = selection.playbook_id == "orb" and not _spread_current(row, records)
    timeframe = selection.timeframe or ("1d" if selection.kind == "setup" else None)
    quote = None
    if not spread_expired and any(
        item.playbook_id == selection.playbook_id and item.level is not None for item in row.setup_playbooks
    ):
        price = _price_obs_from_pool(row.conid, getattr(adapter, "_quote_pool", None), records.now)
        if price.state == "live" and price.valid_until is not None:
            quote = price
    return SetupReviewEvidence(
        row=row, playbook=selection.playbook_id, timeframe=timeframe,
        observation=_chart_observed(row, timeframe, records.now),
        sector=sector_values.get(row.sector_etf), rs=_live_rs(row, records.scope),
        comparison=_comparison(refs, records, selection.playbook_id is not None),
        comparison_requested=bool(refs.peer_refs), quote=quote, spread_expired=spread_expired,
    )


def _expiry(evidence: SetupReviewEvidence, records: _SetupRecords) -> datetime:
    row = evidence.row
    deadlines = [row.valid_until_utc]
    if records.resolved.valid_until_utc is not None:
        deadlines.append(records.resolved.valid_until_utc)
    if evidence.comparison is not None:
        deadlines.append(datetime.fromisoformat(evidence.comparison.valid_until))
    if evidence.playbook == "orb" and not evidence.spread_expired and row.orb_spread_valid_until_utc is not None:
        deadlines.append(row.orb_spread_valid_until_utc)
    if evidence.quote is not None and evidence.quote.valid_until is not None:
        deadlines.append(datetime.fromisoformat(evidence.quote.valid_until))
    return min(deadlines)


def _chart_alert(selection: SetupSelection, evidence: SetupReviewEvidence, now: datetime) -> AgentAlertProposal | None:
    if selection.kind != "chart" or not evidence.observation or evidence.spread_expired:
        return None
    rules, quote = evidence.setup_rules, evidence.quote
    if not rules or not quote or quote.state != "live" or quote.conid != selection.conid:
        return None
    if not quote.valid_until or datetime.fromisoformat(quote.valid_until) <= now:
        return None
    price, last = rules.level, quote.last
    if price is None or not math.isfinite(price) or price < 1e-8:
        return None
    if last is None or not math.isfinite(last) or last <= 0 or last == price:
        return None
    return AgentAlertProposal(
        conid=selection.conid, price=price, direction="crosses_above" if last < price else "crosses_below",
    )


def _fingerprint(selection: SetupSelection, records: _SetupRecords, findings: list[ReviewFinding]) -> str:
    payload = {
        "selection": selection.model_dump(mode="json", exclude={"snapshot_id"}),
        "generation": records.scope.generation,
        "scope": records.guard.model_dump(mode="json"),
        "sector": records.resolved.sector_strip.content_digest if records.resolved.sector_strip else None,
        "rows": [(row.content_digest, row.sources.model_dump(mode="json")) for row in records.resolved.rows],
        "rules": records.scope.rules_revision,
        "leader_revision": records.scope.leader_revision,
        "findings": [(finding.code, finding.facts) for finding in findings],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "setup:v1:" + hashlib.sha256(encoded).hexdigest()


async def _resolve_setup(
    selection: SetupSelection, *, adapter: Any, db: Any, rs: Any, assessment: Any,
) -> ReviewSnapshot:
    if selection.selected_ref is None or selection.connection_id is None:
        return _unresolved(selection, "insufficient")
    try:
        refs = _selection_refs(selection)
    except ValidationError:
        return _unresolved(selection, "unavailable")
    records = await _resolve_records(
        refs, selection.conid, adapter=adapter, db=db, rs=rs, assessment=assessment,
        inspect_filtered=selection.playbook_id is None and not selection.peer_refs,
    )
    if isinstance(records, str):
        return _unresolved(selection, records)
    row = records.resolved.rows[0]
    if row.conid != selection.conid or not all(_current_row(item, records.scope) for item in records.resolved.rows):
        return _unresolved(selection, "changed")
    try:
        evidence = _evaluation(selection, refs, records, adapter)
    except ComparisonDomainError:
        return _unresolved(selection, "changed")
    if extract_scope_guard(adapter) != records.guard:
        return _unresolved(selection, "changed")
    findings = evaluate_setup(evidence)
    return ReviewSnapshot(
        status="ready", label=f"{row.symbol} {'chart' if selection.kind == 'chart' else 'setup'}",
        findings=findings, observed_at=evidence.observation, valid_until=_expiry(evidence, records),
        alert_proposal=_chart_alert(selection, evidence, records.now),
        draft_proposal=derive_draft_proposal(evidence),
        fingerprint=_fingerprint(selection, records, findings),
    )


async def resolve_setup(
    selection: SetupSelection, *, adapter: Any, db: Any, rs: Any, assessment: Any,
) -> ReviewSnapshot:
    setup = await _resolve_setup(selection, adapter=adapter, db=db, rs=rs, assessment=assessment)
    if selection.kind != "chart" or not selection.chart_ref:
        return setup
    chart = chart_review(selection, adapter)
    if chart is None:
        return _unresolved(selection, "changed")
    if not selection.selected_ref:
        return chart
    if setup.status != "ready":
        return chart.model_copy(update={"findings": [*chart.findings, *setup.findings]})
    findings = [item for item in setup.findings if not item.code.startswith("setup_chart_observation")]
    return setup.model_copy(update={
        "findings": [*chart.findings, *findings],
        "observed_at": chart.observed_at,
        "valid_until": min(chart.valid_until, setup.valid_until),
        "fingerprint": f"{setup.fingerprint}:{chart.fingerprint}",
    })

"""Explicit local comparison resolver and revalidation seam for Phase 2A/2B."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import ValidationError

from domain.agent_comparison import (
    ComparisonDomainError,
    ResolutionScopeInput,
    build_facts,
    build_limitations,
    build_projection,
    build_snapshot,
    comparison_key,
    has_comparable_selected_factor,
)
from models.agent_comparison import (
    ComparisonReadyResult,
    ComparisonResult,
    ComparisonSelection,
    ComparisonUnavailableResult,
    Posture,
)
from models.plan_engine import PlaybookSettings
from services.comparison_registry import ComparisonRegistry, extract_scope_guard
from services.discovery_evidence import _rules_revision


def _unavailable(reason: str) -> ComparisonUnavailableResult:
    return ComparisonUnavailableResult(reason=reason)  # type: ignore[arg-type]


def _coerce_selection(selection: ComparisonSelection | dict[str, Any]) -> ComparisonSelection | None:
    if isinstance(selection, ComparisonSelection):
        return selection
    try:
        return ComparisonSelection.model_validate(selection)
    except ValidationError:
        return None


async def _load_playbook_settings(db: Any) -> PlaybookSettings:
    raw = await db.get_setting("orbit.engine.playbooks") if db is not None else None
    return PlaybookSettings.model_validate_json(raw) if raw else PlaybookSettings()


async def _load_watchlist_conids(db: Any) -> set[int]:
    if db is None:
        return set()
    conids: set[int] = set()
    for wl in await db.local_watchlists():
        for row in await db.local_watchlist_rows(wl["id"]):
            cid = int(row.get("conid") or 0)
            if cid > 0:
                conids.add(cid)
    return conids


def _extract_rs_state(rs: Any) -> tuple[bool, str | None, dict[int, float], set[int]]:
    snap = rs.get_snapshot() if rs is not None else None
    if snap is None or getattr(snap, "status", None) != "available":
        return False, None, {}, set()
    rev = getattr(snap, "source_revision", None)
    if not isinstance(rev, str) or not rev:
        return False, None, {}, set()
    ratings: dict[int, float] = {}
    conids: set[int] = set()
    for item in getattr(snap, "items", ()) or ():
        cid = getattr(item, "conid", None)
        if isinstance(cid, int) and cid > 0:
            conids.add(cid)
            pct = getattr(item, "published_percentile", None)
            if pct is not None:
                ratings[cid] = float(pct)
    return True, rev, ratings, conids


def _peek_assessment_state(assessment: Any) -> tuple[Posture, str] | None:
    if assessment is None:
        return None
    peek = getattr(assessment, "peek_current_assessment", None)
    if not callable(peek):
        return None
    current = peek()
    if current is None:
        return None
    posture = getattr(current, "posture", None)
    session = getattr(current, "evidence_session", None)
    if posture not in ("healthy", "selective", "defensive") or not isinstance(session, str) or not session:
        return None
    return posture, session


def _needs_watchlist_check(selection: ComparisonSelection, registry: ComparisonRegistry) -> bool:
    if selection.source not in ("watchlists", "all"):
        return False
    records = [registry._rows.get(ref) for ref in (selection.selected_ref, *selection.peer_refs)]
    return all(records) and any(record.sources.watchlists for record in records if record)


def _assemble_ready_result(
    parsed: ComparisonSelection,
    resolved: Any,
    scope_input: ResolutionScopeInput,
    now_utc: datetime,
) -> ComparisonResult:
    try:
        snapshot = build_snapshot(parsed, resolved.rows, resolved.sector_strip, scope_input, now_utc)
    except ComparisonDomainError as exc:
        return _unavailable(exc.reason)
    facts = build_facts(snapshot)
    if not has_comparable_selected_factor(facts):
        return _unavailable("insufficient_coverage")
    limitations = build_limitations(snapshot)
    return ComparisonReadyResult(
        snapshot=snapshot,
        comparison_key=comparison_key(snapshot),
        valid_until=snapshot.scope.valid_until,
        facts=facts,
        limitations=limitations,
        projection=build_projection(snapshot, facts, limitations),
    )


async def resolve_comparison(
    selection: ComparisonSelection | dict[str, Any],
    *, adapter: Any, db: Any, rs: Any, assessment: Any,
) -> ComparisonResult:
    """Resolve an explicit Ideas comparison locally without network calls or side effects."""
    parsed = _coerce_selection(selection)
    if parsed is None:
        return _unavailable("invalid_selection")
    registry: ComparisonRegistry | None = getattr(getattr(adapter, "_discovery_evidence", None), "comparisons", None)
    scope_guard = extract_scope_guard(adapter)
    if registry is None:
        return _unavailable("evidence_unavailable")
    registry.observe_scope(scope_guard)
    if scope_guard is None or scope_guard.connection_id != parsed.connection_id:
        return _unavailable("evidence_unavailable")
    start_gen = registry.generation
    try:
        watchlists = _needs_watchlist_check(parsed, registry)
        watchlist_conids = await _load_watchlist_conids(db) if watchlists else set()
        settings = await _load_playbook_settings(db)
        rs_available, leader_rev, rs_ratings, rs_conids = _extract_rs_state(rs)
    except (ValueError, TypeError, KeyError, AttributeError):
        return _unavailable("evidence_unavailable")
    registry.observe_scope(extract_scope_guard(adapter))
    if registry.generation != start_gen:
        return _unavailable("evidence_changed")
    result = _resolve_current(
        parsed, registry, scope_guard, adapter, assessment, settings, rs_available, leader_rev, rs_ratings,
        rs_conids, watchlist_conids,
    )
    registry.observe_scope(extract_scope_guard(adapter))
    return result if registry.generation == start_gen else _unavailable("evidence_changed")


def _resolve_current(
    parsed, registry, scope_guard, adapter, assessment, settings, rs_available, leader_rev,
    rs_ratings, rs_conids, watchlist_conids,
) -> ComparisonResult:
    assessed = _peek_assessment_state(assessment)
    if assessed is None:
        return _unavailable("evidence_unavailable")
    now_utc: datetime = registry._now_utc().astimezone(timezone.utc)
    resolved = registry.resolve(
        parsed, scope_guard, now_utc, scanner=getattr(adapter, "_market_scanner", None),
        rs_conids=rs_conids if rs_available else set(), watchlist_conids=watchlist_conids,
    )
    if not resolved.ok:
        return _unavailable(resolved.reason or "evidence_unavailable")
    scope_input = ResolutionScopeInput(
        connection_id=scope_guard.connection_id, generation=registry.generation, posture=assessed[0],
        assessment_session=assessed[1], rules_revision=_rules_revision(settings),
        allowed_postures=tuple(getattr(settings, parsed.playbook_id).postures),
        rs_available=rs_available, leader_revision=leader_rev, rs_ratings=tuple(sorted(rs_ratings.items())),
        effective_filter_scope=resolved.effective_filter_scope, broker_preset=resolved.broker_preset,
        earliest_valid_until=resolved.valid_until_utc,
    )
    return _assemble_ready_result(parsed, resolved, scope_input, now_utc)


async def revalidate(
    selection: ComparisonSelection | dict[str, Any],
    expected_key: str,
    *,
    adapter: Any,
    db: Any,
    rs: Any,
    assessment: Any,
) -> ComparisonResult:
    """Repeat local resolution and fail closed if the semantic comparison key changed."""
    if not isinstance(expected_key, str) or not expected_key.startswith("cmp:v1:"):
        return _unavailable("invalid_selection")
    result = await resolve_comparison(
        selection,
        adapter=adapter,
        db=db,
        rs=rs,
        assessment=assessment,
    )
    if result.status != "ready":
        return result
    if result.comparison_key != expected_key:
        return _unavailable("evidence_changed")
    return result

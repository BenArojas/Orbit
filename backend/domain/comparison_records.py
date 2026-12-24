"""Pure rule verification, filter-scope normalization, and row content digesting."""
from __future__ import annotations

import hashlib
import json
import math
from datetime import date, datetime, timezone
from typing import Any, get_args

from models.agent_comparison import (
    AllowedRuleName,
    FilterScopeSnapshot,
    PlaybookId,
    Posture,
    SetupPlaybookObservation,
    SourceMembership,
    VerifiedPlaybookRecord,
    VerifiedRuleObservation,
)
from models.discovery import Evidence, EvidenceBatch
from models.market_scanner import ScannerHygieneFilters

VALID_PLAYBOOKS = frozenset(get_args(PlaybookId))
VALID_POSTURES = frozenset(get_args(Posture))
ALLOWED_RULES = frozenset(get_args(AllowedRuleName))
PLAYBOOK_RULES = {
    "lpb": {"published_rs", "above_sma_50", "above_sma_200", "sma_50_above_200",
            "weekly_ema_zone_percent", "close_above_prior_high"},
    "bo": {"above_sma_50", "base_days", "base_range_percent", "close_above_base_high",
           "break_volume_ratio", "stop_distance_percent"},
    "bor": {"above_sma_50", "verified_recent_breakout", "retest_distance_percent", "daily_close_holds_level"},
    "ath": {"published_rs", "verified_ath_history", "new_high_within_weeks",
            "retest_distance_percent", "daily_close_holds_old_ath"},
    "orb": {"news_or_earnings_gap", "opening_high_set", "close_above_opening_high", "above_session_vwap", "spread_cents"},
}


def finite_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def parse_iso_date(raw: Any) -> date | None:
    if not isinstance(raw, str) or len(raw) != 10:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


def parse_utc(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo is not None else None


def canonical_digest(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def normalize_filter_scope(filters: ScannerHygieneFilters) -> FilterScopeSnapshot:
    return FilterScopeSnapshot(
        min_price=float(filters.min_price),
        min_avg_dollar_volume=float(filters.min_avg_dollar_volume),
        min_daily_swing_pct=float(filters.min_daily_swing_pct),
        max_daily_swing_pct=(
            float(filters.max_daily_swing_pct) if filters.max_daily_swing_pct is not None else None
        ),
        limit=int(filters.limit),
    )


def _rule_observation(rule: dict, posture: Posture | None) -> VerifiedRuleObservation | None:
    name, value, required = rule["rule"], rule.get("value"), rule.get("required")
    if name == "market_posture":
        if value not in VALID_POSTURES or (posture and value != posture):
            return None
        return VerifiedRuleObservation(rule=name) if isinstance(required, list) and value in required else None
    if name in ("news_or_earnings_gap", "verified_ath_history"):
        if required is not True or value is None or (name == "verified_ath_history" and value is not True):
            return None
        return VerifiedRuleObservation(rule=name)
    threshold = finite_float(required)
    if threshold is None:
        return None
    if name == "new_high_within_weeks":
        observed = parse_iso_date(value)
        return VerifiedRuleObservation(rule=name, threshold=threshold, observation_date=observed) if observed else None
    numeric = finite_float(value)
    return VerifiedRuleObservation(rule=name, numeric_value=numeric, threshold=threshold) if numeric is not None else None


def _verify_one_playbook(pb: Any, posture: Posture | None) -> VerifiedPlaybookRecord | None:
    if not isinstance(pb, dict):
        return None
    pb_id = pb.get("id")
    rules = pb.get("rules")
    if pb_id not in VALID_PLAYBOOKS or pb.get("match") is not True or not isinstance(rules, list) or not rules:
        return None
    projected: list[VerifiedRuleObservation] = []
    for rule in rules:
        if not isinstance(rule, dict):
            return None
        name = rule.get("rule")
        if name not in ALLOWED_RULES or rule.get("pass") is not True or rule.get("coverage") != "known":
            return None
        obs = _rule_observation(rule, posture)
        if obs is None:
            return None
        projected.append(obs)
    expected = PLAYBOOK_RULES[pb_id] | {"market_posture"}
    if len(projected) != len(expected) or {r.rule for r in projected} != expected:
        return None
    projected.sort(key=lambda r: r.rule)
    return VerifiedPlaybookRecord(playbook_id=pb_id, rules=tuple(projected))


def extract_verified_playbooks(analysis: Any, posture: Posture | None = None) -> tuple[VerifiedPlaybookRecord, ...]:
    """Project confirmed matching playbooks using a strict rule allowlist."""
    if not isinstance(analysis, dict):
        return ()
    raw_playbooks = analysis.get("playbooks")
    if not isinstance(raw_playbooks, list):
        return ()
    verified = [rec for pb in raw_playbooks if (rec := _verify_one_playbook(pb, posture)) is not None]
    if len({p.playbook_id for p in verified}) != len(verified):
        return ()
    verified.sort(key=lambda item: item.playbook_id)
    return tuple(verified)


def compute_row_content_digest(
    batch: EvidenceBatch,
    item: Evidence,
    assessment_session: str | None,
    filter_scope: FilterScopeSnapshot | None,
    sources: SourceMembership,
    posture: Posture | None,
    playbooks: tuple[VerifiedPlaybookRecord, ...],
    setup_playbooks: tuple[SetupPlaybookObservation, ...],
    orb_spread_valid_until_utc: datetime | None = None,
) -> str:
    """Stable content digest excluding rolling valid_until so unchanged rows reuse their ref."""
    return canonical_digest({
        "conid": item.conid, "symbol": item.symbol.upper(),
        "sector_etf": item.sector_etf, "sector_source": item.sector_source,
        "rs_percentile": finite_float(item.rs_percentile), "filter_state": item.filter_state,
        "filter_scope": filter_scope.model_dump(mode="json") if filter_scope else None,
        "snapshot_id": batch.snapshot_id, "sources": sources.model_dump(mode="json"),
        "scan_session": batch.session_date, "daily_as_of": item.daily_as_of,
        "intraday_as_of": item.intraday_as_of, "posture": posture,
        "assessment_session": assessment_session, "rules_revision": batch.rules_revision,
        "leader_revision": batch.leader_revision,
        "verified_playbooks": [p.model_dump(mode="json") for p in playbooks],
        "setup_playbooks": [p.model_dump(mode="json") for p in setup_playbooks],
        "orb_spread_valid_until": (
            orb_spread_valid_until_utc.isoformat() if orb_spread_valid_until_utc else None
        ),
    })

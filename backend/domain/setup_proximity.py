"""Pure proximity and near-miss scoring for playbook evaluations."""
from __future__ import annotations

from typing import Any


_RULE_LABELS: dict[str, str] = {
    "market_posture": "market posture",
    "published_rs": "RS leadership rating",
    "above_sma_50": "price above 50-day average",
    "above_sma_200": "price above 200-day average",
    "sma_50_above_200": "50-day above 200-day average",
    "weekly_ema_zone_percent": "distance to 8/9-week average",
    "close_above_prior_high": "close above prior day's high",
    "base_days": "base length",
    "base_range_percent": "base tightness",
    "close_above_base_high": "close above base high",
    "break_volume_ratio": "breakout volume",
    "stop_distance_percent": "stop distance",
    "verified_recent_breakout": "recent breakout",
    "retest_distance_percent": "distance to breakout level",
    "daily_close_holds_level": "close holding breakout level",
    "verified_ath_history": "verified all-time history",
    "new_high_within_weeks": "recent all-time high",
    "daily_close_holds_old_ath": "close holding old all-time high",
    "news_or_earnings_gap": "news or earnings catalyst",
    "opening_high_set": "opening range high",
    "close_above_opening_high": "price above opening range high",
    "above_session_vwap": "price above session VWAP",
    "spread_cents": "bid/ask spread",
}


def _pct_gap(value: Any, required: Any, *, mode: str) -> float | None:
    if not isinstance(value, (int, float)) or not isinstance(required, (int, float)):
        return None
    if required == 0:
        return abs(float(value))
    if mode == "below_target":
        return max(0.0, ((float(required) - float(value)) / abs(float(required))) * 100.0)
    if mode == "above_cap":
        return max(0.0, float(value) - float(required))
    return abs((float(value) - float(required)) / abs(float(required))) * 100.0


def _rule_distance_pct(rule: dict[str, Any]) -> float | None:
    name = rule.get("rule", "")
    val, req = rule.get("value"), rule.get("required")
    if name in {
        "close_above_prior_high", "close_above_base_high", "daily_close_holds_level",
        "daily_close_holds_old_ath", "close_above_opening_high", "above_session_vwap",
        "above_sma_50", "above_sma_200", "sma_50_above_200", "published_rs", "break_volume_ratio",
    }:
        return _pct_gap(val, req, mode="below_target")
    if name in {
        "weekly_ema_zone_percent", "base_range_percent", "stop_distance_percent",
        "retest_distance_percent", "spread_cents",
    }:
        return _pct_gap(val, req, mode="above_cap")
    return None


def _missing_summary(rule: dict[str, Any], distance_pct: float | None) -> str:
    label = _RULE_LABELS.get(rule.get("rule", ""), rule.get("rule", "rule"))
    if distance_pct is None:
        return f"Needs {label}."
    if distance_pct < 0.05:
        return f"Right at {label}."
    return f"{distance_pct:.1f}% away from {label}."


def enrich_playbook_proximity(evaluation: dict[str, Any]) -> dict[str, Any]:
    """Attach near_miss, failed_rules, proximity_pct, and missing_summary to one playbook result."""
    rules = evaluation.get("rules", [])
    failed = [r for r in rules if r.get("pass") is False]
    unknown = [r for r in rules if r.get("pass") is None]
    near_miss = len(failed) == 1 and len(unknown) == 0
    if not near_miss:
        return {
            **evaluation,
            "near_miss": False,
            "failed_rules": [r["rule"] for r in failed],
            "proximity_pct": None,
            "missing_summary": None,
        }
    only_failed = failed[0]
    distance = _rule_distance_pct(only_failed)
    return {
        **evaluation,
        "near_miss": True,
        "failed_rules": [only_failed["rule"]],
        "proximity_pct": round(distance, 2) if distance is not None else None,
        "missing_summary": _missing_summary(only_failed, distance),
    }

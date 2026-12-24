"""Pure Level 2 behavioral edge and live session tilt/guardrail analytics."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from decimal import Decimal

from models.agent_runtime import (
    BehavioralMemoryPreview,
    CoachingCheck,
    PostureEdgeStat,
    SessionGuardrailStat,
)
from services.plan_values import ET

_VALID_POSTURES = {"healthy", "selective", "defensive"}


def _et_day(iso_value: str | None) -> str | None:
    if not iso_value:
        return None
    try:
        dt = datetime.fromisoformat(iso_value)
        return dt.astimezone(ET).date().isoformat() if dt.tzinfo else None
    except (TypeError, ValueError):
        return None


def _r_value(trade: dict) -> Decimal | None:
    raw = trade.get("realized_r")
    if raw is None:
        return None
    try:
        return Decimal(str(raw))
    except Exception:
        return None


def _avg_r(values: list[Decimal]) -> str | None:
    if not values:
        return None
    mean = sum(values, Decimal("0")) / Decimal(len(values))
    return f"{mean:.2f}"


def _build_posture_edges(closed: list[dict]) -> list[PostureEdgeStat]:
    buckets: dict[tuple[str, str], list[Decimal]] = defaultdict(list)
    for trade in closed:
        r_val = _r_value(trade)
        if r_val is None:
            continue
        playbook = str(trade.get("playbook") or "unclassified")
        raw_posture = str((trade.get("journal") or {}).get("market_posture") or "").lower()
        posture = raw_posture if raw_posture in _VALID_POSTURES else "unknown"
        buckets[(playbook, posture)].append(r_val)
    stats: list[PostureEdgeStat] = []
    for (playbook, posture), values in sorted(buckets.items()):
        wins = sum(1 for v in values if v > 0)
        win_rate = Decimal(wins) / Decimal(len(values))
        mean_r = sum(values, Decimal("0")) / Decimal(len(values))
        stats.append(PostureEdgeStat(
            playbook=playbook, posture=posture,  # type: ignore[arg-type]
            trades=len(values), win_rate=f"{win_rate:.4f}", average_r=f"{mean_r:.4f}",
        ))
    return stats


def _build_session_guardrails(closed: list[dict], today_et: str) -> SessionGuardrailStat:
    today_trades = sorted(
        (t for t in closed if _et_day(t.get("closed_at")) == today_et),
        key=lambda t: str(t.get("closed_at") or ""),
    )
    today_r = [r for t in today_trades if (r := _r_value(t)) is not None]
    streak = 0
    for r_val in reversed(today_r):
        if r_val < 0:
            streak += 1
        else:
            break
    open_drive_r = [r for t in closed if t.get("time_of_day") == "open_drive" and (r := _r_value(t)) is not None]
    midday_r = [r for t in closed if t.get("time_of_day") == "midday" and (r := _r_value(t)) is not None]
    net_today = f"{sum(today_r, Decimal('0')):.2f}" if today_r else None
    return SessionGuardrailStat(
        closed_today=len(today_trades),
        consecutive_losses_today=streak,
        net_realized_r_today=net_today,
        opening_30m_average_r=_avg_r(open_drive_r),
        midday_average_r=_avg_r(midday_r),
    )


def build_behavioral_memory(trades: list[dict], today_et: str) -> BehavioralMemoryPreview:
    closed = [t for t in trades if t.get("status") == "closed"]
    return BehavioralMemoryPreview(
        posture_edges=_build_posture_edges(closed),
        session_guardrails=_build_session_guardrails(closed, today_et),
    )


def behavioral_coaching_checks(
    preview: BehavioralMemoryPreview | None, playbook: str, posture: str | None = None,
) -> list[CoachingCheck]:
    if preview is None:
        return []
    checks: list[CoachingCheck] = []
    guard = preview.session_guardrails
    if guard.consecutive_losses_today >= 2:
        checks.append(CoachingCheck(
            severity="risk", category="discipline",
            title=f"{guard.consecutive_losses_today} consecutive stop-outs today",
            detail=f"Session net {guard.net_realized_r_today or '0.00'} R across {guard.closed_today} closed trades. Guard against revenge sizing.",
        ))
    if posture in _VALID_POSTURES:
        edge = next((e for e in preview.posture_edges if e.playbook == playbook and e.posture == posture), None)
        if edge and edge.trades >= 2 and Decimal(edge.average_r) < 0:
            checks.append(CoachingCheck(
                severity="warn", category="history",
                title=f"Negative {posture}-market edge on {playbook}",
                detail=f"{edge.trades} closed {playbook} trades in {posture} markets averaged {Decimal(edge.average_r):.2f} R.",
            ))
    return checks

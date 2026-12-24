"""Pre-Market Gameplan and Unified Post-Close Session Brief service."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from typing import Any

from domain.trade_results import project_trades
from models.agent_brief import PreMarketMetrics, SessionBriefRequest, SessionBriefResponse
from models.agent_runtime import CoachingCheck
from services.agent_coaching import _run_ai_coaching, _safe_holdings, run_eod_debrief
from services.agent_keychain import KeychainUnavailable
from services.agent_memory import coaching_memory_summary
from services.agent_privacy import load_settings
from services.agent_provider import ProviderUnavailable
from services.plan_values import ET
from services.review import connected_review_account


def _sector_leaders(state: Any) -> tuple[list[str], list[str]]:
    adapter = getattr(state, "tws_adapter", None)
    reg = getattr(getattr(adapter, "_discovery_evidence", None), "comparisons", None)
    active_ref = getattr(reg, "_active_sector_ref", None) if reg else None
    strip = reg._sectors.get(active_ref) if (reg and active_ref) else None
    if not strip:
        return [], []
    ranked = sorted(
        (o for o in strip.observations if o.coverage == "available" and o.rs_1w is not None),
        key=lambda o: float(o.rs_1w or 0.0),
        reverse=True,
    )
    leaders = [f"{o.symbol} ({o.rs_1w:+.1f}%)" for o in ranked[:3] if (o.rs_1w or 0) > 0]
    laggards = [f"{o.symbol} ({o.rs_1w:+.1f}%)" for o in reversed(ranked[-2:]) if (o.rs_1w or 0) < 0]
    return leaders, laggards


def _top_matched_symbols(state: Any) -> list[str]:
    adapter = getattr(state, "tws_adapter", None)
    reg = getattr(getattr(adapter, "_discovery_evidence", None), "comparisons", None)
    if reg is None:
        return []
    matched: list[tuple[float, str]] = []
    for conid, ref in reg._active_row_ref.items():
        rec = reg._rows.get(ref)
        if rec and rec.verified_playbooks:
            pb = rec.verified_playbooks[0].playbook_id.upper()
            matched.append((float(rec.rs_percentile or 0.0), f"{rec.symbol} ({pb})"))
    matched.sort(reverse=True)
    return [label for _, label in matched[:4]]


async def _upcoming_earnings_for_conids(db: Any, conids: set[int], today: date) -> list[str]:
    if db is None or not hasattr(db, "get_cached_catalyst"):
        return []
    flagged: list[str] = []
    for cid in sorted(conids)[:25]:
        cat = await db.get_cached_catalyst(cid)
        if not cat or not cat.get("earnings_date") or cat.get("earnings_status") == "unavailable":
            continue
        try:
            days = (date.fromisoformat(str(cat["earnings_date"])[:10]) - today).days
        except ValueError:
            continue
        if 0 <= days <= 5:
            sym = str(cat.get("symbol") or f"#{cid}").upper()
            flagged.append(f"{sym} ({days}d)")
    return flagged


def _pre_market_checks(metrics: PreMarketMetrics) -> list[CoachingCheck]:
    checks: list[CoachingCheck] = []
    if metrics.posture == "defensive":
        checks.append(CoachingCheck(
            severity="warn", category="discipline",
            title="Defensive market stance",
            detail="Most breakout playbooks are gated off. Favor capital preservation and A+ relative strength only.",
        ))
    if metrics.earnings_within_5d:
        checks.append(CoachingCheck(
            severity="risk", category="earnings",
            title="Earnings within 5 days on active plans",
            detail=f"Upcoming reports: {', '.join(metrics.earnings_within_5d)}.",
        ))
    if metrics.overnight_open_plans > 0:
        checks.append(CoachingCheck(
            severity="info", category="overnight",
            title=f"{metrics.overnight_open_plans} overnight Orbit trade(s)",
            detail="Verify protective stop orders before the 9:30 AM ET opening bell.",
        ))
    if metrics.watching_plans > 0 or metrics.active_alerts > 0:
        checks.append(CoachingCheck(
            severity="info", category="discipline",
            title=f"{metrics.watching_plans} watched plan(s) · {metrics.active_alerts} active alert(s)",
            detail="Review preflight levels so you aren't improvising during the opening drive.",
        ))
    return checks


async def _collect_pre_market_metrics(state: Any, db: Any, now: datetime, account_id: str | None, account_hash: str | None) -> PreMarketMetrics:
    today_date = now.astimezone(ET).date()
    today_et = today_date.isoformat()
    assess = getattr(state, "market_assessment", None)
    peek = getattr(assess, "peek_current_assessment", None)
    current_assess = peek() if callable(peek) else None
    posture = getattr(current_assess, "posture", None)
    if posture not in ("healthy", "selective", "defensive"):
        posture = None
    leaders, laggards = _sector_leaders(state)
    plans = await db.engine_plans() if hasattr(db, "engine_plans") else []
    watching = [p for p in plans if (p.get("draft") or {}).get("watching")]
    plan_conids = {int((p.get("draft") or {}).get("conid") or 0) for p in plans} - {0}
    alerts = await db.get_trigger_rules(enabled_only=True) if hasattr(db, "get_trigger_rules") else []
    overnight_open = 0
    if account_id or account_hash:
        records = await db.review_records(account_id=account_id, account_hash=account_hash)
        trades, _ = project_trades(records, now)
        overnight_open = sum(1 for t in trades if t.get("status") == "open")
    earnings = await _upcoming_earnings_for_conids(db, plan_conids, today_date)
    return PreMarketMetrics(
        session_date=today_et,
        posture=posture,
        leading_sectors=leaders,
        lagging_sectors=laggards,
        overnight_open_plans=overnight_open,
        watching_plans=len(watching),
        active_alerts=len(alerts),
        earnings_within_5d=earnings,
        top_matched_symbols=_top_matched_symbols(state),
    )


async def run_session_brief(state: Any, db: Any, request: SessionBriefRequest) -> SessionBriefResponse:
    if request.phase == "close":
        debrief = await run_eod_debrief(
            state, db, session_date=request.date, include_ai=request.include_ai, connection=request.connection,
        )
        return SessionBriefResponse(
            phase="close", status=debrief.status, pre_market=None, debrief=debrief.metrics,
            content=debrief.content, checks=debrief.checks,
            shared_positions=debrief.shared_positions, used_memory=debrief.used_memory,
        )
    return await _run_pre_market_brief(state, db, request)


async def _run_pre_market_brief(state: Any, db: Any, request: SessionBriefRequest) -> SessionBriefResponse:
    now = datetime.now(timezone.utc)
    adapter = getattr(state, "tws_adapter", None)
    account_id, account_hash, mode = connected_review_account(adapter)
    metrics = await _collect_pre_market_metrics(
        state, db, now, account_id if mode != "disconnected" else None, account_hash if mode != "disconnected" else None,
    )
    checks = _pre_market_checks(metrics)
    settings = await load_settings(db)
    positions = _safe_holdings(adapter, account_id) if (mode != "disconnected" and settings.share_positions) else None
    memory = await coaching_memory_summary(db, settings.memory_level)
    stance_label = (metrics.posture or "unassessed").capitalize()
    fallback = (
        f"Pre-Market {metrics.session_date}: Stance is {stance_label}. "
        f"{metrics.overnight_open_plans} open trade(s), {metrics.watching_plans} watched plan(s), "
        f"and {metrics.active_alerts} active alert(s)."
    )
    if not request.include_ai:
        return SessionBriefResponse(
            phase="pre_market", status="local_only", pre_market=metrics, debrief=None,
            content=fallback, checks=checks, shared_positions=bool(positions is not None), used_memory=memory is not None,
        )
    payload: dict[str, Any] = {"pre_market": metrics.model_dump(), "local_checks": [c.model_dump() for c in checks]}
    if memory is not None:
        payload["review_memory"] = memory
    if positions is not None:
        payload["positions"] = [{"symbol": p["symbol"], "quantity": p["quantity"]} for p in positions[:50]]
    shared, used_mem = bool(settings.share_positions and positions is not None), memory is not None
    try:
        status, content, final_share, final_mem = await _run_ai_coaching(state, db, "pre_market_brief", payload, request.connection)
        shared, used_mem = bool(final_share and positions is not None), bool(final_mem and memory is not None)
    except (KeychainUnavailable, ProviderUnavailable, TimeoutError, RuntimeError):
        status, content = "unavailable", f"AI provider unavailable. {fallback}"
    return SessionBriefResponse(
        phase="pre_market", status=status, pre_market=metrics, debrief=None,
        content=content, checks=checks, shared_positions=shared, used_memory=used_mem,
    )

"""Read-only contextual Agent coaching: Pre-Trade Devil's Advocate & End-of-Day Debrief."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from decimal import Decimal

from domain.agent_behavioral_memory import behavioral_coaching_checks
from domain.review_analytics import build_review_analytics
from domain.trade_results import project_trades
from models.agent_runtime import CoachingCheck, CritiqueResponse, DebriefMetrics, DebriefResponse
from models.plan_engine import PlanDraft
from services.agent_keychain import KeychainUnavailable
from services.agent_memory import behavioral_memory_preview, coaching_memory_summary, summarize_coaching_trades
from services.agent_privacy import load_settings
from services.agent_provider import ProviderUnavailable
from services.plan_values import ET
from services.review import connected_review_account


def _et_day(iso_value: str | None) -> str | None:
    if not iso_value:
        return None
    try:
        dt = datetime.fromisoformat(iso_value)
        return dt.astimezone(ET).date().isoformat() if dt.tzinfo else None
    except (TypeError, ValueError):
        return None


def _safe_holdings(adapter, account_id: str | None = None) -> list[dict] | None:
    if adapter is None or not adapter.is_connected():
        return None
    snap = adapter.get_reconciliation()
    if not snap:
        return None
    return [
        {
            "symbol": str(getattr(p, "symbol", "")).upper(),
            "conid": int(getattr(p, "conid", 0) or 0),
            "quantity": float(getattr(p, "position", 0)),
            "market_value": float(getattr(p, "market_value", 0) or 0),
        }
        for p in getattr(snap, "positions", [])
        if float(getattr(p, "position", 0)) != 0 and (account_id is None or getattr(p, "account", None) == account_id)
    ]


async def _load_critique_target(db, *, plan_id: str | None, scenario_tree_id: str | None) -> dict | None:
    if plan_id:
        plan = await db.engine_plan(plan_id)
        if not plan:
            return None
        draft = PlanDraft.model_validate(plan["draft"])
        meta = await db.get_cached_contract_metadata(draft.conid)
        symbol = str((meta or {}).get("symbol") or f"Contract {draft.conid}").upper()
        return {
            "kind": "plan", "label": f"{symbol} {draft.direction} {draft.instrument} plan",
            "conid": draft.conid, "symbol": symbol, "playbook": draft.playbook or "unclassified",
            "direction": draft.direction, "instrument": draft.instrument,
            "entry": str(draft.entry), "stop": str(draft.stop) if draft.stop else None,
            "targets": [str(t) for t in draft.targets], "risk_budget": str(draft.risk_budget),
        }
    tree = await db.scenario_tree(scenario_tree_id)
    if not tree:
        return None
    root_plan = await db.engine_plan(tree["root_plan_id"])
    draft = PlanDraft.model_validate(root_plan["draft"]) if root_plan else None
    return {
        "kind": "scenario", "label": f"Scenario: {tree['name']} ({tree['underlying_symbol']})",
        "conid": int(tree["underlying_conid"]), "symbol": str(tree["underlying_symbol"]).upper(),
        "playbook": (draft.playbook if draft else None) or "unclassified",
        "direction": draft.direction if draft else "long",
        "instrument": draft.instrument if draft else "stock",
        "branches": [{"label": n["label"], "branch_kind": n["branch_kind"]} for n in tree.get("nodes", [])],
        "risk_budget": str(draft.risk_budget) if draft else None,
    }


def _earnings_check(catalyst: dict | None, today: date) -> CoachingCheck | None:
    if not catalyst or not catalyst.get("earnings_date"):
        return None
    try:
        days = (date.fromisoformat(str(catalyst["earnings_date"])[:10]) - today).days
    except ValueError:
        return None
    if 0 <= days <= 5:
        sev = "risk" if days <= 2 else "warn"
        return CoachingCheck(
            severity=sev, category="earnings",
            title=f"Earnings in {days} day{'s' if days != 1 else ''}",
            detail=f"Scheduled earnings on {catalyst['earnings_date']}. Gap risk can bypass stops.",
        )
    return None


def _history_checks(memory: dict | None, playbook: str) -> list[CoachingCheck]:
    if not memory:
        return []
    checks: list[CoachingCheck] = []
    pb = next((p for p in memory["playbooks"] if p["playbook"] == playbook), None)
    if pb and pb["trades"] >= 2 and Decimal(pb["average_r"]) < 0:
        checks.append(CoachingCheck(
            severity="warn", category="history",
            title=f"Negative recent edge on {playbook}",
            detail=f"{pb['trades']} closed trades, win rate {float(pb['win_rate']) * 100:.0f}%, avg {pb['average_r']} R.",
        ))
    deviated = next((d for d in memory["discipline"] if d["key"] == "deviated"), None)
    if deviated and deviated["trades"] >= 2:
        checks.append(CoachingCheck(
            severity="warn", category="discipline",
            title="Watch plan discipline",
            detail=f"{deviated['trades']} past trades had widened stops or early exits (avg {deviated['average_r'] or 'n/a'} R).",
        ))
    return checks


def _concentration_checks(positions: list[dict] | None, target_symbol: str) -> list[CoachingCheck]:
    if not positions:
        return []
    checks: list[CoachingCheck] = []
    if any(p["symbol"] == target_symbol for p in positions):
        checks.append(CoachingCheck(
            severity="risk", category="concentration",
            title=f"Already holding {target_symbol}",
            detail=f"You already hold an open {target_symbol} position. Adding increases single-name exposure.",
        ))
    if len(positions) >= 6:
        checks.append(CoachingCheck(
            severity="warn", category="concentration",
            title=f"{len(positions)} open positions active",
            detail="Managing many concurrent positions increases correlation and focus risk.",
        ))
    return checks


def _sanitize_outbound_payload(payload: dict, *, share_positions: bool, memory_level: int, task: str) -> dict:
    clean = json.loads(json.dumps(payload, default=str))
    if not share_positions:
        clean.pop("positions", None)
        if "local_checks" in clean:
            clean["local_checks"] = [c for c in clean["local_checks"] if c.get("category") != "concentration"]
        if "session" in clean:
            clean["session"]["overnight_holdings_shared"] = None
            clean["session"].pop("net_realized_usd", None)
    if memory_level == 0:
        clean.pop("review_memory", None)
        if task == "critique" and "local_checks" in clean:
            clean["local_checks"] = [
                c for c in clean["local_checks"] if c.get("category") not in ("history", "discipline")
            ]
    return clean


async def _run_ai_coaching(state, db, task: str, payload: dict, requested_conn) -> tuple[str, str, bool, bool]:
    settings = await load_settings(db)
    conn = settings.connection
    if requested_conn is not None and requested_conn != conn:
        return "unavailable", "The agent connection changed. Review settings and try again.", False, False
    key = await state.agent_keys[conn.provider].load()
    if not key:
        return "local_only", "Local checks ready. Connect an AI provider in Settings for narrative coaching.", False, False
    latest = await load_settings(db)
    if latest.connection != conn:
        return "unavailable", "The agent connection changed. Review settings and try again.", False, False
    clean = _sanitize_outbound_payload(
        payload, share_positions=latest.share_positions, memory_level=latest.memory_level, task=task,
    )
    text_in = f"Orbit read-only context: {json.dumps(clean, default=str)}"
    result = await state.agent_provider.run(task, {"input": text_in}, key=key, connection=conn)
    return "answered", result.text.replace(key, "[redacted]"), latest.share_positions, bool(latest.memory_level)


def _current_posture(state) -> str | None:
    assess = getattr(state, "market_assessment", None)
    peek = getattr(assess, "peek_current_assessment", None)
    current = peek() if callable(peek) else None
    return getattr(current, "posture", None)


async def run_devils_advocate(state, db, *, plan_id: str | None, scenario_tree_id: str | None, connection) -> CritiqueResponse | None:
    target = await _load_critique_target(db, plan_id=plan_id, scenario_tree_id=scenario_tree_id)
    if target is None:
        return None
    settings = await load_settings(db)
    memory = await coaching_memory_summary(db, settings.memory_level)
    behavioral = await behavioral_memory_preview(db, settings.memory_level)
    catalyst = await db.get_cached_catalyst(target["conid"])
    positions = _safe_holdings(getattr(state, "tws_adapter", None)) if settings.share_positions else None
    checks: list[CoachingCheck] = []
    if (ec := _earnings_check(catalyst, datetime.now(timezone.utc).date())) is not None:
        checks.append(ec)
    checks.extend(_history_checks(memory, target["playbook"]))
    checks.extend(behavioral_coaching_checks(behavioral, target["playbook"], _current_posture(state)))
    checks.extend(_concentration_checks(positions, target["symbol"]))
    if not checks:
        checks.append(CoachingCheck(
            severity="info", category="history",
            title="No immediate local red flags",
            detail="No near-term earnings conflict or negative playbook streak found in local records.",
        ))
    payload = {"target": target, "local_checks": [c.model_dump() for c in checks]}
    if memory is not None:
        payload["review_memory"] = memory
    if positions is not None:
        payload["positions"] = [{"symbol": p["symbol"], "quantity": p["quantity"]} for p in positions[:50]]
    shared, used_mem = bool(settings.share_positions and positions is not None), memory is not None
    try:
        status, content, final_share, final_mem = await _run_ai_coaching(state, db, "critique", payload, connection)
        shared, used_mem = bool(final_share and positions is not None), bool(final_mem and memory is not None)
    except (KeychainUnavailable, ProviderUnavailable, TimeoutError, RuntimeError):
        status, content = "unavailable", "AI provider unavailable; local Devil's Advocate checks are shown above."
    return CritiqueResponse(
        status=status, target_label=target["label"], content=content, checks=checks,
        shared_positions=shared, used_memory=used_mem,
    )


def _debrief_checks(metrics: DebriefMetrics) -> list[CoachingCheck]:
    checks: list[CoachingCheck] = []
    if metrics.deviated_count > 0:
        checks.append(CoachingCheck(
            severity="warn", category="discipline",
            title=f"{metrics.deviated_count} plan deviation(s) today",
            detail="Review widened stops or early exits before tomorrow's open.",
        ))
    if metrics.avg_slippage_cents is not None and Decimal(metrics.avg_slippage_cents) > Decimal("5"):
        checks.append(CoachingCheck(
            severity="warn", category="slippage",
            title=f"Entry slippage averaged {metrics.avg_slippage_cents}c",
            detail="Consider tighter limit entries or avoiding thin opening spreads.",
        ))
    if metrics.unmatched_count > 0:
        checks.append(CoachingCheck(
            severity="risk", category="unmatched",
            title=f"{metrics.unmatched_count} unmatched broker item(s)",
            detail="Reconcile fills or position changes placed outside Orbit plans.",
        ))
    if metrics.overnight_open_plans > 0:
        checks.append(CoachingCheck(
            severity="info", category="overnight",
            title=f"{metrics.overnight_open_plans} open Orbit trade(s) overnight",
            detail="Verify protective stops and upcoming earnings before tomorrow's open.",
        ))
    return checks


def _was_open_on_day(trade: dict, target_day: str) -> bool:
    opened = _et_day(trade.get("opened_at"))
    if opened is None or opened > target_day:
        return False
    if trade["status"] == "open":
        return True
    closed = _et_day(trade.get("closed_at"))
    return closed is not None and closed > target_day


def _build_debrief_metrics(
    target_day: str, today_et: str, trades: list[dict], unmatched: list[dict], positions: list[dict] | None,
) -> DebriefMetrics:
    day_closed = [t for t in trades if t["status"] == "closed" and _et_day(t.get("closed_at")) == target_day]
    overnight = [t for t in trades if _was_open_on_day(t, target_day)]
    day_unmatched = [u for u in unmatched if _et_day(u.get("at") or u.get("observed_to")) == target_day]
    summary = build_review_analytics(day_closed)["summary"]
    followed = sum(1 for t in day_closed if t.get("discipline") == "followed_plan")
    deviated = sum(1 for t in day_closed if t.get("discipline") in ("widened_stop", "early_exit", "widened_and_early"))
    shared_count = len(positions) if (positions is not None and target_day == today_et) else None
    return DebriefMetrics(
        session_date=target_day, closed_trades=len(day_closed), open_trades=len(overnight),
        net_realized_usd=summary["net_realized_usd"], average_r=summary["expectancy_r"],
        avg_slippage_cents=summary["avg_slippage_cents"], followed_plan_count=followed,
        deviated_count=deviated, unmatched_count=len(day_unmatched),
        overnight_open_plans=len(overnight), overnight_holdings_shared=shared_count,
    )


async def run_eod_debrief(state, db, *, session_date: str | None, include_ai: bool, connection) -> DebriefResponse:
    now = datetime.now(timezone.utc)
    today_et = now.astimezone(ET).date().isoformat()
    target_day = session_date or today_et
    adapter = getattr(state, "tws_adapter", None)
    account_id, account_hash, mode = connected_review_account(adapter)
    if mode == "disconnected":
        return DebriefResponse(
            status="local_only", metrics=_build_debrief_metrics(target_day, today_et, [], [], None),
            content="Connect your broker account to review its trades.", checks=[],
            shared_positions=False, used_memory=False,
        )
    records = await db.review_records(account_id=account_id, account_hash=account_hash)
    trades, unmatched = project_trades(records, now, stories=True)
    settings = await load_settings(db)
    positions = _safe_holdings(adapter, account_id) if settings.share_positions and target_day == today_et else None
    memory = summarize_coaching_trades(trades) if settings.memory_level else None
    metrics = _build_debrief_metrics(target_day, today_et, trades, unmatched, positions)
    checks = _debrief_checks(metrics)
    payload = {"session": metrics.model_dump(), "checks": [c.model_dump() for c in checks]}
    if memory is not None:
        payload["review_memory"] = memory
    if positions is not None:
        payload["positions"] = [{"symbol": p["symbol"], "quantity": p["quantity"]} for p in positions[:50]]
    fallback = f"Session {target_day}: {metrics.closed_trades} closed trade(s), net ${metrics.net_realized_usd}."
    shared, used_mem = bool(settings.share_positions and positions is not None), memory is not None
    if not include_ai:
        status, content = "local_only", fallback
    elif target_day != today_et and settings.memory_level == 0:
        status, content = "local_only", f"Private memory mode excludes past-session AI debriefs. {fallback}"
    else:
        try:
            status, content, final_share, final_mem = await _run_ai_coaching(state, db, "debrief", payload, connection)
            shared, used_mem = bool(final_share and positions is not None), bool(final_mem and memory is not None)
        except (KeychainUnavailable, ProviderUnavailable, TimeoutError, RuntimeError):
            status, content = "unavailable", f"AI provider unavailable. {fallback}"
    response = DebriefResponse(
        status=status, metrics=metrics, content=content, checks=checks,
        shared_positions=shared, used_memory=used_mem,
    )
    if account_hash and hasattr(db, "upsert_agent_debrief"):
        await db.upsert_agent_debrief(
            account_hash=account_hash,
            session_date=target_day,
            status=status,
            content=content,
            metrics=metrics.model_dump(mode="json"),
            checks=[c.model_dump(mode="json") for c in checks],
        )
    return response

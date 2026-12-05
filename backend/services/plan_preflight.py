"""Send-time plan preflight: contract checks, guardrail blocks, and preview payload."""
import asyncio
import hashlib
import os
from datetime import datetime, timedelta

from models.plan_engine import PlanDraft
from services.market_data_quality import quote_quality
from services.latency_trace import latency_enabled, time_read
from services.plan_packaging import package, session_bounds, sizing
from services.plan_values import ET, number
from services.tws_account_scope import verify_trading_identity


def verify_engine_contract(metadata, draft):
    expected = "OPT" if draft.instrument == "option" else "STK"
    if metadata.get("secType") != expected or metadata.get("currency") != "USD":
        raise ValueError("Only verified USD stock and long single-leg option contracts are supported")
    if expected == "OPT" and (number(metadata.get("multiplier")) != 100 or metadata.get("right") not in {"C", "P"}):
        raise ValueError("Only standard 100-share long calls/puts are supported")


def _market_blocks(adapter, draft, policy, quality, quote):
    reasons = []
    if getattr(adapter, "_kill_switch_active", False):
        reasons.append("kill_switch_active")
    if not quality["entry_data_eligible"]:
        reasons.append("quote_not_eligible")
    if quote.bid is not None and quote.ask is not None:
        if number(quote.ask) - number(quote.bid) > policy.max_spread:
            reasons.append("spread")
        if number(quote.ask) > draft.entry:
            reasons.append("chase_limit")
    if draft.trigger is not None and draft.entry - draft.trigger > policy.chase:
        reasons.append("chase_budget")
    return reasons


def _risk_ledger_blocks(draft, policy, ledger, size, now):
    reasons = []
    if draft.risk_budget > policy.max_risk:
        reasons.append("max_risk")
    if size["quantity"] == 0:
        reasons.append("risk_budget_too_small")
    if ledger["incomplete"]:
        reasons.append("unresolved_executions_or_commissions")
    if number(ledger["realized_loss_today"]) >= policy.daily_loss_limit:
        reasons.append("daily_loss")
    if ledger["cooldown_until"] and datetime.fromisoformat(ledger["cooldown_until"]) > now:
        reasons.append("cooldown")
    return reasons


def _session_blocks(draft, plan, bounds, now):
    reasons = []
    if bounds is None or not bounds[0] <= now < bounds[1]:
        reasons.append("outside_regular_hours")
    if draft.horizon == "intraday" and datetime.fromisoformat(plan["created_at"]).astimezone(ET).date() != now.astimezone(ET).date():
        reasons.append("intraday_plan_needs_today_revision")
    if draft.horizon == "intraday" and bounds and now >= bounds[1] - timedelta(minutes=5):
        reasons.append("time_exit_reached")
    if draft.entry_expires_at and draft.entry_expires_at <= now:
        reasons.append("entry_expired")
    return reasons


def _buying_power_blocks(account, size, now):
    reasons = []
    buying_power = account.get("summary", {}).get("BuyingPower", {})
    try:
        observed = datetime.fromisoformat(account["received_at"])
        if account.get("summary_freshness") != "fresh" or observed.tzinfo is None or not 0 <= (now - observed).total_seconds() <= 5:
            reasons.append("buying_power_stale")
    except (ValueError, KeyError, TypeError):
        reasons.append("buying_power_unknown")
    try:
        if buying_power.get("currency") != "USD":
            reasons.append("buying_power_unknown")
        elif number(buying_power.get("value")) < number(size["notional"]):
            reasons.append("buying_power")
    except ValueError:
        reasons.append("buying_power_unknown")
    return reasons


def _preview_payload(plan, size, legs, reasons, quality, quote, now, draft):
    return {
        "plan": plan, "sizing": size, "legs": legs, "eligible": not reasons, "blocks": reasons,
        "quote": quality, "market_data_type": quote.market_data_type, "checked_at": now.isoformat(),
        "capabilities": {
            "order_submission": True, "paper_only": True, "option_brackets": False,
            "stop_changes": "parent-linked brackets only; explicit OCA edits disabled",
            "single_parent_partial_fill_verified": False,
        },
        "execution_note": (
            "Long single-leg option entry only. Full premium at risk; no bracket, automatic stop, or automatic target. Close manually."
            if draft.instrument == "option"
            else "Preflight snapshot only. Hold 0.4 s to submit this exact revision to your paper account; all guards re-check at send time."
        ),
    }


async def _fresh_read(name, operation, *args, **kwargs):
    with time_read(name):
        return await operation(*args, **kwargs)


async def _entry_reads(adapter, conid, metadata, *, experiment: bool = True):
    quote = lambda: _fresh_read("get_quote", adapter.get_quote, conid, contract_info=metadata)
    account = lambda: _fresh_read("entry_account_snapshot", adapter.entry_account_snapshot)
    if not experiment:
        return await quote(), await account()
    results = await asyncio.gather(quote(), account(), return_exceptions=True)
    for item in results:
        if isinstance(item, BaseException):
            raise item
    return tuple(results)


async def prewarm_plan(engine, plan_id: str, revision: int) -> dict:
    """Read-only prefetch triggered during the 400 ms Arm hold to warm quote + margin."""
    plan = await engine.plan(plan_id, revision)
    draft = PlanDraft.model_validate(plan["draft"])
    verify_trading_identity(engine.adapter)
    metadata = await engine.adapter.contract_metadata(draft.conid)
    quote_res, acct_res = await asyncio.gather(
        engine.adapter.get_quote(draft.conid, contract_info=metadata),
        engine.adapter.entry_account_snapshot(),
        return_exceptions=True,
    )
    quote_warm = not isinstance(quote_res, BaseException) and bool(getattr(quote_res, "entry_data_eligible", False))
    account_warm = not isinstance(acct_res, BaseException) and acct_res.get("summary_freshness") == "fresh"
    return {"plan_id": plan_id, "conid": draft.conid, "quote_warm": quote_warm, "account_warm": account_warm}


async def evaluate_plan(engine, plan_id, revision, *, register_orders: bool):
    plan = await engine.plan(plan_id, revision)
    draft = PlanDraft.model_validate(plan["draft"])
    verify_trading_identity(engine.adapter)
    with time_read("contract_metadata"):
        metadata = await engine.adapter.contract_metadata(draft.conid)
    verify_engine_contract(metadata, draft)
    size = sizing(draft, number(metadata.get("min_tick")))
    policy, ledger = await asyncio.gather(engine.settings(), engine.reconcile())
    quote, account = await _entry_reads(engine.adapter, draft.conid, metadata, experiment=True)
    now = engine.now()
    quality = quote_quality(quote.received_at, quote.market_data_type, quote.bid, quote.ask, now=now)
    reasons = []
    reasons += _market_blocks(engine.adapter, draft, policy, quality, quote)
    reasons += _risk_ledger_blocks(draft, policy, ledger, size, now)
    bounds = session_bounds(now)
    reasons += _session_blocks(draft, plan, bounds, now)
    reasons += _buying_power_blocks(account, size, now)
    positions = engine.adapter.get_reconciliation().positions
    if any(p.conid == draft.conid and p.position != 0 for p in positions):
        reasons.append("existing_position_no_averaging")
    account_id = verify_trading_identity(engine.adapter)
    await engine.plan(plan_id, revision)
    legs = package(plan, size, now=now) if bounds or draft.horizon == "swing" else []
    for leg in legs:
        leg["conid"] = draft.conid
    account_hash = hashlib.sha256(account_id.encode()).hexdigest()
    if register_orders:
        await engine.db.register_engine_orders(plan_id, revision, legs, account_hash)
    payload = _preview_payload(plan, size, legs, reasons, quality, quote, now, draft)
    return plan, draft, metadata, size, legs, reasons, account_hash, payload

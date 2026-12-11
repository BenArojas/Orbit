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


def _verify_option_leg(metadata: dict, label: str) -> None:
    if metadata.get("secType") != "OPT" or metadata.get("currency") != "USD":
        raise ValueError(f"Only verified USD 100-share option contracts are supported ({label})")
    if number(metadata.get("multiplier")) != 100 or metadata.get("right") not in {"C", "P"}:
        raise ValueError(f"Only standard 100-share calls/puts are supported ({label})")


def _verify_spread_legs(metadata: dict, short_metadata: dict, draft: PlanDraft) -> None:
    sp = draft.spread
    _verify_option_leg(metadata, "long leg")
    _verify_option_leg(short_metadata, "short leg")
    long_exp = str(metadata.get("expiry") or "")[:8]
    short_exp = str(short_metadata.get("expiry") or "")[:8]
    if (
        metadata.get("symbol") != short_metadata.get("symbol")
        or metadata.get("right") != sp.right
        or short_metadata.get("right") != sp.right
        or long_exp != sp.expiry
        or short_exp != sp.expiry
    ):
        raise ValueError("Vertical spread legs must match draft right, symbol, and expiration")
    if (
        number(metadata.get("strike")) != sp.long_strike
        or number(short_metadata.get("strike")) != sp.short_strike
    ):
        raise ValueError("Vertical spread broker strikes do not match draft strikes")
    tc_long, tc_short = metadata.get("trading_class"), short_metadata.get("trading_class")
    if tc_long and tc_short and tc_long != tc_short:
        raise ValueError("Vertical spread legs must share the same option trading class")


def verify_engine_contract(metadata, draft, *, short_metadata: dict | None = None):
    if draft.instrument == "option_spread":
        if draft.spread is None or short_metadata is None:
            raise ValueError("Vertical spread requires verified metadata for both option legs")
        _verify_spread_legs(metadata, short_metadata, draft)
        return
    expected = "OPT" if draft.instrument == "option" else "STK"
    if metadata.get("secType") != expected or metadata.get("currency") != "USD":
        raise ValueError("Only verified USD stock and long option contracts are supported")
    if expected == "OPT":
        _verify_option_leg(metadata, "option")


def _market_blocks(adapter, draft, policy, quality, quote):
    reasons = []
    if getattr(adapter, "_kill_switch_active", False):
        reasons.append("kill_switch_active")
    if not quality["entry_data_eligible"]:
        reasons.append("quote_not_eligible")
    if quote.bid is not None and quote.ask is not None:
        if number(quote.ask) - number(quote.bid) > policy.max_spread:
            reasons.append("spread")
        is_short = getattr(draft, "direction", "long") == "short"
        if is_short:
            if number(quote.bid) < draft.entry:
                reasons.append("chase_limit")
        elif number(quote.ask) > draft.entry:
            reasons.append("chase_limit")
    if draft.trigger is not None:
        gap = (draft.trigger - draft.entry) if getattr(draft, "direction", "long") == "short" else (draft.entry - draft.trigger)
        if gap > policy.chase:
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


def _execution_note(draft: PlanDraft) -> str:
    if draft.instrument == "option_spread":
        return "Defined-risk vertical debit spread (atomic BAG LMT). Max loss is capped at net debit before fees; close manually."
    if draft.instrument == "option":
        return "Long single-leg option entry only. Full premium at risk; no bracket, automatic stop, or automatic target. Close manually."
    return "Preflight snapshot only. Hold 0.4 s to submit this exact revision to your paper account; all guards re-check at send time."


def _preview_payload(plan, size, legs, reasons, quality, quote, now, draft, what_if=None, shortability=None, warnings=None):
    return {
        "plan": plan, "sizing": size, "legs": legs, "eligible": not reasons, "blocks": reasons,
        "warnings": list(warnings or []),
        "quote": quality, "market_data_type": quote.market_data_type, "checked_at": now.isoformat(),
        "what_if": what_if, "shortability": shortability,
        "capabilities": {
            "order_submission": True, "paper_only": True, "option_brackets": False,
            "vertical_debit_spreads": True,
            "stop_changes": "parent-linked brackets only; explicit OCA edits disabled",
            "single_parent_partial_fill_verified": False,
        },
        "execution_note": _execution_note(draft),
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


def _verify_plan_account(adapter, draft: PlanDraft) -> str:
    return adapter.assert_paper_identity() if draft.paper_only else verify_trading_identity(adapter)


async def prewarm_plan(engine, plan_id: str, revision: int) -> dict:
    """Read-only prefetch triggered during the 400 ms Arm hold to warm quote + margin."""
    plan = await engine.plan(plan_id, revision)
    draft = PlanDraft.model_validate(plan["draft"])
    _verify_plan_account(engine.adapter, draft)
    metadata = await engine.adapter.contract_metadata(draft.conid)
    quote_res, acct_res = await asyncio.gather(
        engine.adapter.get_quote(draft.conid, contract_info=metadata),
        engine.adapter.entry_account_snapshot(),
        return_exceptions=True,
    )
    quote_warm = not isinstance(quote_res, BaseException) and bool(getattr(quote_res, "entry_data_eligible", False))
    account_warm = not isinstance(acct_res, BaseException) and acct_res.get("summary_freshness") == "fresh"
    return {"plan_id": plan_id, "conid": draft.conid, "quote_warm": quote_warm, "account_warm": account_warm}


def _spread_order_metadata(long_meta: dict, draft: PlanDraft) -> dict:
    sp = draft.spread
    return {
        **long_meta,
        "secType": "BAG",
        "symbol": long_meta.get("symbol") or sp.underlying_symbol,
        "currency": "USD",
        "combo_legs": [
            {"conid": sp.long_conid, "ratio": 1, "action": "BUY", "exchange": "SMART"},
            {"conid": sp.short_conid, "ratio": 1, "action": "SELL", "exchange": "SMART"},
        ],
    }


def _combo_quote_and_quality(long_q, short_q, now):
    from models.tws_execution_assistant import QuoteSnapshot
    q1 = quote_quality(long_q.received_at, long_q.market_data_type, long_q.bid, long_q.ask, now=now)
    q2 = quote_quality(short_q.received_at, short_q.market_data_type, short_q.bid, short_q.ask, now=now)
    net_bid = float(number(long_q.bid) - number(short_q.ask)) if (long_q.bid is not None and short_q.ask is not None) else None
    net_ask = float(number(long_q.ask) - number(short_q.bid)) if (long_q.ask is not None and short_q.bid is not None) else None
    valid_book = net_ask is not None and net_ask > 0 and net_bid is not None and net_bid <= net_ask
    eligible = bool(q1["entry_data_eligible"] and q2["entry_data_eligible"] and valid_book)
    quality = {**q1, "entry_data_eligible": eligible}
    combo_q = QuoteSnapshot(
        bid=net_bid,
        ask=net_ask,
        market_data_type=long_q.market_data_type if eligible else "unavailable",
        received_at=long_q.received_at if eligible else None,
    )
    return combo_q, quality


async def _load_plan_metadata(adapter, draft: PlanDraft):
    with time_read("contract_metadata"):
        metadata = await adapter.contract_metadata(draft.conid)
        short_meta = (
            await adapter.contract_metadata(draft.spread.short_conid)
            if draft.instrument == "option_spread" and draft.spread is not None
            else None
        )
    verify_engine_contract(metadata, draft, short_metadata=short_meta)
    return metadata, short_meta


async def _whatif_for(adapter, draft: PlanDraft, order_meta: dict, legs: list[dict], register_orders: bool):
    if not register_orders or not legs:
        return None
    preview_fn = getattr(adapter, "preview_what_if", None)
    if not callable(preview_fn):
        return None
    res = await preview_fn(conid=draft.conid, metadata=order_meta, legs=legs)
    return res.model_dump(mode="json") if hasattr(res, "model_dump") else res


async def _load_entry_quotes(adapter, draft: PlanDraft, metadata: dict, short_meta: dict | None):
    if draft.instrument == "option_spread" and draft.spread is not None and short_meta is not None:
        long_q, short_q, account = await asyncio.gather(
            _fresh_read("get_quote", adapter.get_quote, draft.conid, contract_info=metadata),
            _fresh_read("get_quote_short", adapter.get_quote, draft.spread.short_conid, contract_info=short_meta),
            _fresh_read("entry_account_snapshot", adapter.entry_account_snapshot),
        )
        return long_q, short_q, account
    quote, account = await _entry_reads(adapter, draft.conid, metadata, experiment=True)
    return quote, None, account


def _tag_legs_for_ledger(legs: list[dict], draft: PlanDraft) -> None:
    for leg in legs:
        leg["conid"] = draft.conid
        if draft.instrument == "option_spread" and draft.spread is not None:
            leg["sec_type"] = "BAG"
            leg["combo_conids"] = [draft.spread.long_conid, draft.spread.short_conid]


async def evaluate_plan(engine, plan_id, revision, *, register_orders: bool):
    plan = await engine.plan(plan_id, revision)
    draft = PlanDraft.model_validate(plan["draft"])
    _verify_plan_account(engine.adapter, draft)
    metadata, short_meta = await _load_plan_metadata(engine.adapter, draft)
    tick = number("0.01") if draft.instrument == "option_spread" else number(metadata.get("min_tick"))
    size = sizing(draft, tick)
    policy, ledger = await asyncio.gather(engine.settings(), engine.reconcile())
    quote, short_q, account = await _load_entry_quotes(engine.adapter, draft, metadata, short_meta)
    now = engine.now()
    if short_q is not None and draft.spread is not None:
        quote, quality = _combo_quote_and_quality(quote, short_q, now)
        order_meta = _spread_order_metadata(metadata, draft)
    else:
        quality = quote_quality(quote.received_at, quote.market_data_type, quote.bid, quote.ask, now=now)
        order_meta = metadata
    reasons = await _collect_blocks(engine, draft, plan, policy, ledger, size, quality, quote, account, now)
    warnings = await _earnings_guard_check(engine, draft, policy, now, reasons)
    shortability = None
    if draft.instrument == "stock" and draft.direction == "short":
        from services.tws_shortable import read_shortable_shares
        shortability = await read_shortable_shares(engine.adapter, draft.conid, metadata, size["quantity"])
        if not shortability["eligible"]:
            reasons.append("not_shortable")
    account_id = _verify_plan_account(engine.adapter, draft)
    await engine.plan(plan_id, revision)
    bounds = session_bounds(now)
    legs = package(plan, size, now=now) if bounds or draft.horizon == "swing" else []
    _tag_legs_for_ledger(legs, draft)
    account_hash = hashlib.sha256(account_id.encode()).hexdigest()
    if register_orders:
        await engine.db.register_engine_orders(plan_id, revision, legs, account_hash)
    what_if = await _whatif_for(engine.adapter, draft, order_meta, legs, register_orders)
    payload = _preview_payload(plan, size, legs, reasons, quality, quote, now, draft, what_if=what_if, shortability=shortability, warnings=warnings)
    return plan, draft, order_meta, size, legs, reasons, account_hash, payload


async def _earnings_guard_check(engine, draft: PlanDraft, policy, now: datetime, reasons: list[str]) -> list[str]:
    """Check fresh earnings date for swing plans and warn or block within earnings_guard_days."""
    if draft.horizon != "swing" or policy.earnings_guard_mode == "off":
        return []
    getter = getattr(engine.db, "get_cached_catalyst", None)
    if not callable(getter):
        return []
    target_conid = draft.spread.underlying_conid if draft.spread else (
        draft.option_anchor.underlying_conid if draft.option_anchor else draft.conid
    )
    today_et = now.astimezone(ET).date()
    record = await getter(target_conid)
    stale = not record or str(record.get("fetched_date") or "")[:10] != today_et.isoformat()
    if stale and getattr(engine, "catalyst_service", None) is not None:
        try:
            snap = await engine.catalyst_service.get_catalyst(target_conid)
            record = {"earnings_date": snap.earnings_date, "earnings_status": snap.earnings_status, "fetched_date": today_et.isoformat()}
            stale = False
        except Exception:
            pass
    if stale or not record or record.get("earnings_status") == "unavailable":
        if policy.earnings_guard_mode == "block":
            reasons.append("earnings_data_unavailable")
            return []
        return ["earnings_data_unavailable"]
    earn_date = record.get("earnings_date")
    if not earn_date:
        return []
    try:
        from datetime import date as _date
        days = (_date.fromisoformat(str(earn_date)[:10]) - today_et).days
    except ValueError:
        return []
    if 0 <= days <= policy.earnings_guard_days:
        if policy.earnings_guard_mode == "block":
            reasons.append("earnings_window")
            return []
        return ["earnings_window"]
    return []


async def _pyramid_eligible(engine, draft: PlanDraft) -> bool:
    """Controlled pyramid add is unlocked only when live broker stops cover Lot 1 at or past breakeven."""
    from decimal import Decimal
    from services.live_trade_context import build_trade_context
    if not draft.parent_plan_id:
        return False
    try:
        ctx = await build_trade_context(engine, engine.db, engine.adapter, draft.parent_plan_id, engine._adapter_connected)
    except Exception:
        return False
    parent_draft = ctx["draft"]
    if parent_draft.conid != draft.conid or parent_draft.direction != draft.direction:
        return False
    open_stops = ctx["open_stops"]
    if ctx["open_qty"] <= 0 or ctx["avg_entry"] is None or not open_stops:
        return False
    covered = sum((Decimal(str(o.quantity)) for o in open_stops), Decimal(0))
    prices = [number(o.stop_price) for o in open_stops if o.stop_price is not None]
    if covered < ctx["open_qty"] or len(prices) != len(open_stops):
        return False
    if draft.direction == "short":
        return max(prices) <= ctx["avg_entry"]
    return min(prices) >= ctx["avg_entry"]


async def _collect_blocks(engine, draft, plan, policy, ledger, size, quality, quote, account, now):
    bounds = session_bounds(now)
    reasons = []
    reasons += _market_blocks(engine.adapter, draft, policy, quality, quote)
    reasons += _risk_ledger_blocks(draft, policy, ledger, size, now)
    reasons += _session_blocks(draft, plan, bounds, now)
    reasons += _buying_power_blocks(account, size, now)
    positions = engine.adapter.get_reconciliation().positions
    blocked_conids = {draft.conid, draft.spread.short_conid} if draft.spread is not None else {draft.conid}
    has_existing = any(p.conid in blocked_conids and p.position != 0 for p in positions)
    if draft.parent_plan_id:
        if not await _pyramid_eligible(engine, draft):
            reasons.append("pyramid_parent_not_at_breakeven")
    elif has_existing:
        reasons.append("existing_position_no_averaging")
    return reasons

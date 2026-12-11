"""Phase 6 Live snapshot assembly: orbit trades, catch-up, holdings, and account summary."""
import asyncio
from datetime import datetime
from decimal import Decimal

from exceptions import IBKRError
from models.plan_engine import PlanDraft
from services.live_holdings_view import (
    account_summary_base, apply_account_snapshot, holding_row, holding_values,
    unmatched_position_change, working_orders_view,
)
from services.live_market_reads import live_price, load_spy_completed_bars, vs_spy_3m
from services.live_trade_card import (
    build_trade_card, can_lock_to_entry, event_summary, event_time,
    partial_fill_info, target1_fork_info, timeline_items, trade_pnl, worst_case_estimate,
)
from services.live_trade_context import build_trade_context
from services.plan_values import ET, number
from services.tws_account_scope import verify_trading_identity
from services.tws_errors import TwsPlaceOrderGuardError


async def _ledger_or_offline(engine, db, connected):
    if connected:
        return await engine.reconcile()
    return {
        "trades": [], "unmatched_execution_count": 0, "realized_loss_today": "0",
        "incomplete": False, "cooldown_until": await db.engine_cooldown(),
    }


def _verified_account(adapter, connected) -> str | None:
    if not connected:
        return None
    try:
        return verify_trading_identity(adapter)
    except TwsPlaceOrderGuardError:
        return None


def _lock_reasons(adapter, connected, ledger, policy, now):
    lock_reasons = []
    if not connected:
        lock_reasons.append("gateway_disconnected")
    if getattr(adapter, "_kill_switch_active", False):
        lock_reasons.append("kill_switch_active")
    if number(ledger["realized_loss_today"]) >= policy.daily_loss_limit:
        lock_reasons.append("daily_loss")
    if ledger["cooldown_until"] and datetime.fromisoformat(ledger["cooldown_until"]) > now:
        lock_reasons.append("cooldown")
    if ledger["incomplete"]:
        lock_reasons.append("unresolved_executions_or_commissions")
    return lock_reasons


def _trade_card_for_plan(plan, ctx, metadata, symbol, current_px, mdt, order_state, status, lock_reasons, connected):
    draft = ctx["draft"]
    open_qty, bought = ctx["open_qty"], ctx["bought"]
    planned_qty, avg_entry = ctx["planned_qty"], ctx["avg_entry"]
    current_stop, realized_pnl, multiplier = ctx["current_stop"], ctx["realized_pnl"], ctx["multiplier"]
    unrealized_pnl, total_pnl = trade_pnl(
        open_qty=open_qty, bought=bought, avg_entry=avg_entry,
        current_px=current_px, realized_pnl=realized_pnl, multiplier=multiplier,
    )
    worst_case, worst_case_note = worst_case_estimate(
        draft=draft, open_qty=open_qty, avg_entry=avg_entry, current_stop=current_stop,
        realized_pnl=realized_pnl, multiplier=multiplier,
    )
    unfilled_qty, partial_fill = partial_fill_info(
        draft=draft, open_entries=ctx["open_entries"], planned_qty=planned_qty,
        bought=bought, open_qty=open_qty, avg_entry=avg_entry,
        current_stop=current_stop, multiplier=multiplier, connected=connected,
    )
    target1_fork = target1_fork_info(
        draft=draft, ctx=ctx, open_qty=open_qty, realized_pnl=realized_pnl,
        avg_entry=avg_entry, current_stop=current_stop, current_px=current_px,
    )
    timeline = timeline_items(ctx["events"], symbol)
    card = build_trade_card({
        "plan": plan, "draft": draft, "metadata": metadata, "symbol": symbol, "ctx": ctx,
        "status": status, "planned_qty": planned_qty, "unfilled_qty": unfilled_qty,
        "avg_entry": avg_entry, "current_px": current_px, "mdt": mdt,
        "realized_pnl": realized_pnl, "unrealized_pnl": unrealized_pnl, "total_pnl": total_pnl,
        "current_stop": current_stop,
        "can_stop_to_entry": can_lock_to_entry(ctx, avg_entry, current_stop, current_px),
        "lock_reasons": lock_reasons, "connected": connected,
        "worst_case": worst_case, "worst_case_note": worst_case_note,
        "partial_fill": partial_fill, "target1_fork": target1_fork,
        "timeline": timeline, "order_state": order_state,
    })
    return card, timeline


async def _plan_metadata(adapter, draft, connected):
    symbol = str(draft.conid)
    metadata = None
    if connected:
        try:
            metadata = await adapter.contract_metadata(draft.conid)
            symbol = metadata.get("symbol") or symbol
        except (IBKRError, RuntimeError, TimeoutError):
            pass

    return symbol, metadata


async def _collect_orbit_trades(engine, db, adapter, plans, connected, connected_fn, lock_reasons):
    all_orbit_refs: set[str] = set()
    active_orbit_conids: dict[int, Decimal] = {}
    orbit_trades = []
    catch_up_events = []
    for plan in plans:
        orders = await db.engine_plan_orders(plan["id"])
        if not any(o["submitted"] for o in orders):
            continue
        ctx = await build_trade_context(engine, db, adapter, plan["id"], connected_fn)
        all_orbit_refs |= ctx["all_refs"]
        draft: PlanDraft = ctx["draft"]

        symbol, metadata = await _plan_metadata(adapter, draft, connected)

        current_px, mdt = await live_price(adapter, connected_fn, draft.conid, metadata)
        if ctx["open_qty"] > 0:
            active_orbit_conids[draft.conid] = active_orbit_conids.get(draft.conid, Decimal(0)) + ctx["open_qty"]

        order_state = await engine.plan_order_status(plan["id"])
        status = order_state["status"]
        if status not in {"armed", "partially_filled", "open", "closed", "disconnected_at_broker"}:
            # Include recently canceled/inactive plans in catch-up only, not active trade cards.
            for ev in ctx["events"]:
                catch_up_events.append({
                    "plan_id": plan["id"], "symbol": symbol, "kind": ev["kind"],
                    "time": event_time(ev),
                    "summary": event_summary(symbol, ev),
                })
            continue

        card, timeline = _trade_card_for_plan(
            plan, ctx, metadata, symbol, current_px, mdt, order_state, status, lock_reasons, connected,
        )
        for item in timeline:
            catch_up_events.append({"plan_id": plan["id"], "symbol": symbol, **item})
        orbit_trades.append(card)
    return orbit_trades, all_orbit_refs, active_orbit_conids, catch_up_events


async def _collect_holdings(engine, data, connected_fn, raw_positions, active_orbit_conids, protect_stop_by_conid, today_et):
    non_zero = [pos for pos in raw_positions if pos.position != 0]
    if not non_zero:
        return [], [], Decimal(0), Decimal(0), False
    vals_by_pos = [holding_values(pos) for pos in non_zero]
    stock_positions = [pos for pos, vals in zip(non_zero, vals_by_pos) if not vals["is_option"]]
    spy_id, spy_bars = (
        await load_spy_completed_bars(engine, data, connected_fn)
        if stock_positions else (None, None)
    )
    vs_spy_values = await asyncio.gather(*(
        vs_spy_3m(engine, data, connected_fn, pos.conid, spy_id=spy_id, spy_bars=spy_bars)
        for pos in stock_positions
    ))
    vs_spy_by_conid = {pos.conid: val for pos, val in zip(stock_positions, vs_spy_values)}

    holdings = []
    unmatched_position_changes = []
    invested_total = Decimal(0)
    day_pnl_total = Decimal(0)
    has_day_pnl = False
    for pos, vals in zip(non_zero, vals_by_pos):
        is_orbit = pos.conid in active_orbit_conids
        if is_orbit:
            change = unmatched_position_change(pos, active_orbit_conids[pos.conid])
            if change is not None:
                unmatched_position_changes.append(change)
        if vals["mkt_val"] is not None:
            invested_total += vals["mkt_val"]
        if pos.daily_pnl is not None:
            day_pnl_total += Decimal(str(pos.daily_pnl))
            has_day_pnl = True
        from domain.stop_presets import compute_holding_protect_presets
        stop_px = protect_stop_by_conid.get(pos.conid)
        presets = (
            compute_holding_protect_presets(market_price=vals["mkt_px"])
            if (not vals["is_option"] and vals["qty"] > 0 and stop_px is None and vals["mkt_px"] is not None)
            else []
        )
        holdings.append(holding_row(
            pos, vals, is_orbit=is_orbit,
            stop_px=stop_px,
            vs_spy=vs_spy_by_conid.get(pos.conid) if not vals["is_option"] else None,
            today_et=today_et,
            protect_presets=presets,
        ))
    return holdings, unmatched_position_changes, invested_total, day_pnl_total, has_day_pnl


def _apply_total_open_risk(account_summary: dict, orbit_trades: list[dict], holdings: list[dict]) -> None:
    total_risk = sum((Decimal(str(t.get("open_risk_at_stop") or "0")) for t in orbit_trades), Decimal(0))
    for h in holdings:
        if h.get("is_orbit"):
            continue
        if h.get("is_option") and h.get("at_risk_value"):
            total_risk += Decimal(str(h["at_risk_value"]))
        elif h.get("protection_status") == "protected" and h.get("stop_price") and h.get("market_price"):
            quantity = Decimal(str(h.get("quantity") or 0))
            diff = Decimal(str(h["market_price"])) - Decimal(str(h["stop_price"]))
            if quantity < 0:
                diff = -diff
            if diff > 0:
                total_risk += diff * abs(quantity)
    account_summary["total_open_risk_at_stops"] = f"{total_risk:.2f}"
    acct_val = account_summary.get("account_value")
    if acct_val and Decimal(str(acct_val)) > 0:
        account_summary["total_open_risk_pct"] = round(float((total_risk / Decimal(str(acct_val))) * 100), 2)


async def _account_summary(adapter, connected, has_positions, invested_total, day_pnl_total, has_day_pnl):
    account_summary = account_summary_base(has_positions, invested_total, day_pnl_total, has_day_pnl)
    if connected:
        try:
            snap = await adapter.entry_account_snapshot()
            apply_account_snapshot(account_summary, snap)
        except (IBKRError, RuntimeError, TimeoutError, ValueError):
            pass
    return account_summary


def _snapshot_payload(now, connected, paper_verified, policy, ledger, lock_reasons,
                      orbit_trades, catch_up_events, unmatched_position_changes,
                      holdings, working_orders, account_summary):
    return {
        "checked_at": now.isoformat(),
        "connected": connected,
        "paper_verified": paper_verified,
        "disconnected_message": (
            None if connected else "Gateway is disconnected. Live prices stopped and placing is locked. Stops and targets already at IBKR keep working."
        ),
        "guardrails": {
            "max_risk": str(policy.max_risk),
            "daily_loss_limit": str(policy.daily_loss_limit),
            "realized_loss_today": ledger["realized_loss_today"],
            "cooldown_until": ledger["cooldown_until"],
            "locked": bool(lock_reasons),
            "lock_reasons": lock_reasons,
        },
        "orbit_trades": orbit_trades,
        "catch_up": {
            "events": catch_up_events[:25],
            "unmatched_execution_count": ledger["unmatched_execution_count"],
            "unmatched_position_changes": unmatched_position_changes,
            "incomplete": ledger["incomplete"],
            "has_unmatched": bool(ledger["unmatched_execution_count"] or unmatched_position_changes),
        },
        "holdings": holdings,
        "working_orders": working_orders,
        "account_summary": account_summary,
    }


async def build_live_snapshot(engine, db, adapter, data, connected_fn):
    now = engine.now()
    connected = connected_fn()
    policy = await engine.settings()
    ledger = await _ledger_or_offline(engine, db, connected)
    verified_account = _verified_account(adapter, connected)
    lock_reasons = _lock_reasons(adapter, connected, ledger, policy, now)
    plans = await db.engine_plans()
    orbit_trades, all_orbit_refs, active_orbit_conids, catch_up_events = await _collect_orbit_trades(
        engine, db, adapter, plans, connected, connected_fn, lock_reasons,
    )

    # Broker holdings & non-Orbit working orders (Scenario 16)
    recon = adapter.get_reconciliation() if connected else None
    raw_positions = getattr(recon, "positions", []) if recon else []
    raw_open_orders = getattr(recon, "open_orders", []) if recon else []
    held_quantities = {p.conid: p.position for p in raw_positions
                       if verified_account and getattr(p, "account", None) in {None, verified_account}}
    working_orders, protect_stop_by_conid = working_orders_view(raw_open_orders, all_orbit_refs, held_quantities)
    holdings, unmatched_position_changes, invested_total, day_pnl_total, has_day_pnl = await _collect_holdings(
        engine, data, connected_fn, raw_positions, active_orbit_conids,
        protect_stop_by_conid, now.astimezone(ET).date(),
    )
    account_summary = await _account_summary(
        adapter, connected, bool(raw_positions), invested_total, day_pnl_total, has_day_pnl,
    )
    _apply_total_open_risk(account_summary, orbit_trades, holdings)
    catch_up_events.sort(key=lambda item: item.get("time") or "", reverse=True)
    return _snapshot_payload(
        now, connected, verified_account is not None, policy, ledger, lock_reasons,
        orbit_trades, catch_up_events, unmatched_position_changes,
        holdings, working_orders, account_summary,
    )

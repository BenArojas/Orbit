"""Phase 6 Live snapshot assembly: orbit trades, catch-up, holdings, and account summary."""
import asyncio
from datetime import datetime
from decimal import Decimal

from domain.option_exit import exit_block
from exceptions import IBKRError
from models.plan_engine import PlanDraft
from services.live_holdings_view import (
    account_summary_base, apply_account_snapshot, holding_row, holding_values,
    unmatched_position_change, working_orders_view,
)
from services.live_market_reads import live_price, load_spy_completed_bars, vs_spy_3m
from services.live_options import load_exit_scope, read_option_positions
from services.live_trade_card import (
    build_trade_card, can_lock_to_entry, event_summary, event_time,
    partial_fill_info, target1_fork_info, timeline_items, trade_pnl, worst_case_estimate,
)
from services.live_trade_context import build_trade_context
from services.plan_store import PlanConflict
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
        direction=draft.direction,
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


async def _trade_view_state(engine, adapter, plan_id, ctx, option, connected, connected_fn):
    draft = ctx["draft"]
    if option is None:
        symbol, metadata = await _plan_metadata(adapter, draft, connected)
        current_px, mdt = await live_price(adapter, connected_fn, draft.conid, metadata)
        return symbol, metadata, current_px, mdt, await engine.plan_order_status(plan_id)
    contract = option.legs[0]
    metadata = {"right": contract.right, "expiry": contract.expiry, "strike": contract.strike}
    if option.state == "closed" and not option.entered:
        order_state = await engine.plan_order_status(plan_id)
    else:
        order_state = {
            "status": "partially_filled" if option.state == "open" and ctx["open_entries"] else option.state,
            "open_orders": [
                {"order_id": o.order_id, "order_ref": o.order_ref, "status": o.status,
                 "side": o.side, "quantity": o.quantity, "order_type": o.order_type}
                for o in ctx["open_orders"]
            ],
        }
    return option.symbol, metadata, option.mark, option.quote_source, order_state


def _apply_option_position(card, position, active_orbit_conids):
    card["option_position"] = position.model_dump(mode="json")
    card["open_risk_at_stop"] = str(position.entry_cost) if position.entry_cost is not None else None
    if position.kind == "option_spread":
        card["can_exit"] = False
    if position.state == "closed":
        realized = f"{position.realized_pnl:.2f}" if position.realized_pnl is not None else None
        card.update(realized_pnl=realized, total_pnl=realized, unrealized_pnl=None, unrealized_r=None)
    if position.state != "closed" and position.open_pnl is None:
        card.update(unrealized_pnl=None, total_pnl=None, unrealized_r=None, r_multiple=None)
    if position.state == "check_positions":
        card.update(can_exit=False, exit_block_reason=position.attention_reason, can_cancel_armed=False)
    if position.state in {"open", "check_positions"}:
        for leg in position.legs:
            if leg.quantity:
                active_orbit_conids[leg.conid] = leg.quantity


def _inactive_plan_events(plan, symbol, events):
    return [{"plan_id": plan["id"], "symbol": symbol, "kind": event["kind"],
             "time": event_time(event), "summary": event_summary(symbol, event)} for event in events]


async def _collect_orbit_trades(engine, db, adapter, plans, connected, connected_fn, lock_reasons, option_positions=None):
    if option_positions is None:
        has_options = any(plan["draft"].get("instrument") in {"option", "option_spread"} for plan in plans)
        option_positions = await read_option_positions(engine) if has_options else {}
    all_orbit_refs: set[str] = set()
    active_orbit_conids: dict[int, Decimal] = {}
    orbit_trades = []
    catch_up_events = []
    for plan in plans:
        orders = await db.engine_plan_orders(plan["id"])
        if not any(o["submitted"] for o in orders):
            continue
        option = option_positions.get(plan["id"])
        ctx = await build_trade_context(engine, db, adapter, plan["id"], connected_fn, option_position=option)
        all_orbit_refs |= ctx["all_refs"]
        draft: PlanDraft = ctx["draft"]

        symbol, metadata, current_px, mdt, order_state = await _trade_view_state(
            engine, adapter, plan["id"], ctx, option, connected, connected_fn,
        )
        if option is None and ctx["open_qty"] > 0:
            active_orbit_conids[draft.conid] = active_orbit_conids.get(draft.conid, Decimal(0)) + ctx["open_qty"]

        status = order_state["status"]
        if status not in {"armed", "partially_filled", "open", "closed", "check_positions", "disconnected_at_broker"}:
            # Include recently canceled/inactive plans in catch-up only, not active trade cards.
            catch_up_events.extend(_inactive_plan_events(plan, symbol, ctx["events"]))
            continue

        card, timeline = _trade_card_for_plan(
            plan, ctx, metadata, symbol, current_px, mdt, order_state, status, lock_reasons, connected,
        )
        if option is not None:
            _apply_option_position(card, option, active_orbit_conids)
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
    incomplete = any(
        (t.get("option_position") or {}).get("state") in {"check_positions", "disconnected_at_broker"}
        for t in orbit_trades
    )
    for h in holdings:
        if h.get("is_orbit"):
            continue
        if h.get("is_option") and (h.get("exit_block_reason") or not h.get("at_risk_value")):
            incomplete = True
        elif h.get("is_option") and h.get("at_risk_value"):
            total_risk += Decimal(str(h["at_risk_value"]))
        elif h.get("protection_status") == "protected" and h.get("stop_price") and h.get("market_price"):
            quantity = Decimal(str(h.get("quantity") or 0))
            diff = Decimal(str(h["market_price"])) - Decimal(str(h["stop_price"]))
            if quantity < 0:
                diff = -diff
            if diff > 0:
                total_risk += diff * abs(quantity)
    account_summary["open_risk_incomplete"] = incomplete
    account_summary["total_open_risk_at_stops"] = None if incomplete else f"{total_risk:.2f}"
    acct_val = account_summary.get("account_value")
    if account_summary["total_open_risk_at_stops"] is not None and acct_val and Decimal(str(acct_val)) > 0:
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


def _apply_exit_scope(scope, orbit_trades, holdings):
    for trade in orbit_trades:
        plan_id = trade["plan_id"]
        reason = exit_block(scope, trade["conid"], plan_id)
        if reason:
            trade.update(can_exit=False, exit_block_reason=reason)
        if plan_id in scope.spread_plans:
            trade.update(
                can_cancel_armed=plan_id in scope.unfilled_spreads and trade["status"] == "armed",
                can_modify_stop=False, can_tighten=False, can_stop_to_entry=False, can_widen=False,
                can_partial_trim=False, can_pyramid_add=False,
            )
    for holding in holdings:
        reason = exit_block(scope, holding["conid"], None)
        if reason:
            holding["exit_block_reason"] = reason
        holding["can_exit"] = bool(scope.account and not reason and holding["quantity"] > 0 and not holding["is_orbit"])


async def build_live_snapshot(engine, db, adapter, data, connected_fn):
    now = engine.now()
    connected = connected_fn()
    policy = await engine.settings()
    ledger = await _ledger_or_offline(engine, db, connected)
    verified_account = _verified_account(adapter, connected)
    lock_reasons = _lock_reasons(adapter, connected, ledger, policy, now)
    plans = await db.engine_plans()
    scope = await load_exit_scope(engine)
    option_positions = await read_option_positions(engine, scope=scope)
    orbit_trades, all_orbit_refs, active_orbit_conids, catch_up_events = await _collect_orbit_trades(
        engine, db, adapter, plans, connected, connected_fn, lock_reasons, option_positions,
    )

    # Broker holdings & non-Orbit working orders (Scenario 16)
    recon = scope.reconciliation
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
    if verified_account != _verified_account(adapter, connected_fn()):
        raise PlanConflict("The broker account changed while building Live. Refresh positions.")
    _apply_exit_scope(scope, orbit_trades, holdings)
    _apply_total_open_risk(account_summary, orbit_trades, holdings)
    catch_up_events.sort(key=lambda item: item.get("time") or "", reverse=True)
    return _snapshot_payload(
        now, connected, scope.account is not None and scope.account == verified_account, policy, ledger, lock_reasons,
        orbit_trades, catch_up_events, unmatched_position_changes,
        holdings, working_orders, account_summary,
    )

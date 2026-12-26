"""Pure live trade card computations: events, P&L, fork, timeline, and card assembly."""
from decimal import Decimal


def event_summary(symbol, event):
    kind = event["kind"]
    p = event["payload"]
    if kind == "submission":
        return f"Submitted {symbol} revision {p.get('revision')} ({p.get('status')})"
    if kind == "execution":
        verb = "Bought" if p.get("side") == "BOT" else "Sold"
        return f"{verb} {p.get('quantity')} {symbol} at ${p.get('price')}"
    if kind == "stop_tightened":
        return f"Stop tightened to ${p.get('new_stop')}"
    if kind == "stop_to_entry":
        return f"Stop moved to entry (${p.get('new_stop')})"
    if kind == "stop_widened":
        return f"Stop widened to ${p.get('new_stop')} — \"{p.get('reason')}\""
    if kind == "fork_resolved":
        auto = " (45s default)" if p.get("auto_expired") else ""
        return f"Target 1 choice: {p.get('choice')}{auto}"
    if kind == "trade_exited":
        return f"Exited {p.get('quantity')} {symbol} at market"
    if kind == "remainder_canceled":
        status = p.get("protection_status")
        suffix = " (protection mismatch — verify stop)" if status in {"mismatch", "unprotected"} else ""
        return f"Canceled unfilled remainder on {symbol}{suffix}"
    if kind == "guardrail_canceled":
        return f"Armed entry canceled by guardrail ({', '.join(p.get('guardrail_reasons', []))})"
    if kind == "entry_canceled":
        return f"Armed entry canceled on {symbol}"
    if kind == "partial_trim":
        return f"Trimmed {p.get('trimmed_quantity')} {symbol}; {p.get('surviving_quantity')} shares left"
    if kind == "stop_trailing_enabled":
        return f"Converted stop to {p.get('order_type')}"
    if kind == "holding_adopted":
        return f"Adopted {p.get('quantity')} {symbol} into Orbit (stop ${p.get('stop')})"
    return f"{symbol}: {kind}"


def event_time(event):
    return (event["payload"].get("at") or event["payload"].get("executed_at")
            or event["payload"].get("submitted_at") or event["payload"].get("created_at"))


def trade_pnl(*, open_qty, bought, avg_entry, current_px, realized_pnl, multiplier, direction: str = "long"):
    unrealized_pnl = None
    total_pnl = None
    if open_qty > 0 and avg_entry is not None and current_px is not None:
        per_unit = (avg_entry - current_px) if direction == "short" else (current_px - avg_entry)
        unrealized_pnl = per_unit * open_qty * multiplier
        total_pnl = realized_pnl + unrealized_pnl
    elif open_qty == 0 and bought > 0:
        unrealized_pnl = Decimal(0)
        total_pnl = realized_pnl
    return unrealized_pnl, total_pnl


def worst_case_estimate(*, draft, open_qty, avg_entry, current_stop, realized_pnl, multiplier):
    worst_case = None
    worst_case_note = "Gaps, slippage, and fees can exceed this estimate."
    if open_qty > 0 and avg_entry is not None:
        if draft.instrument == "option":
            worst_case = realized_pnl - (avg_entry * open_qty * multiplier)
            worst_case_note = "Full option premium at risk before fees. Manual exit only; no automatic stop."
        elif current_stop is not None:
            is_short = draft.direction == "short"
            per_unit = (avg_entry - current_stop) if is_short else (current_stop - avg_entry)
            worst_case = realized_pnl + per_unit * open_qty * multiplier
            locked_note = (
                "At or below entry by plan; gaps or slippage can still lose."
                if is_short else "At or above entry by plan; gaps or slippage can still lose."
            )
            worst_case_note = (
                locked_note if worst_case >= 0 else "If stop is hit; gaps, slippage, and fees can exceed this estimate."
            )
    return worst_case, worst_case_note


def partial_fill_info(*, draft, open_entries, planned_qty, bought, open_qty, avg_entry, current_stop, multiplier, connected):
    unfilled_qty = max(Decimal(0), planned_qty - bought) if open_entries else Decimal(0)
    partial_fill = None
    if bought > 0 and unfilled_qty > 0 and open_entries:
        per_unit = (
            ((current_stop - avg_entry) if draft.direction == "short" else (avg_entry - current_stop))
            if (draft.instrument == "stock" and avg_entry is not None and current_stop is not None)
            else None
        )
        actual_risk = (
            per_unit * open_qty * multiplier
            if per_unit is not None
            else (avg_entry * open_qty * multiplier if avg_entry is not None else draft.risk_budget)
        )
        partial_fill = {
            "filled": str(bought),
            "total": str(planned_qty),
            "unfilled": str(unfilled_qty),
            "actual_risk": f"{max(Decimal(0), actual_risk):.2f}",
            "planned_risk": str(draft.risk_budget),
            "can_cancel_remainder": connected,
        }
    return unfilled_qty, partial_fill


def can_lock_to_entry(ctx, avg_entry, current_stop, current_px):
    if not (ctx["can_modify_stop"] and avg_entry is not None and current_stop is not None):
        return False
    if getattr(ctx.get("draft"), "direction", "long") == "short":
        return bool(current_stop > avg_entry and (current_px is None or current_px < avg_entry))
    return bool(current_stop < avg_entry and (current_px is None or current_px > avg_entry))


def target1_fork_info(*, draft, ctx, open_qty, realized_pnl, avg_entry, current_stop, current_px):
    # Target 1 fork detection (Scenario 11)
    fork_events = [e for e in ctx["events"] if e["kind"] == "fork_resolved"]
    if not (len(draft.targets) >= 2 and ctx["t1_sold"] > 0 and open_qty > 0 and not fork_events):
        return None
    return {
        "active": True,
        "target_price": str(ctx["t1_price"] or draft.targets[0]),
        "sold_quantity": str(ctx["t1_sold"]),
        "realized_pnl": f"{realized_pnl:.2f}",
        "remaining_quantity": str(open_qty),
        "next_target": str(draft.targets[1]),
        "can_move_stop_to_entry": can_lock_to_entry(ctx, avg_entry, current_stop, current_px),
        "default_seconds": 45,
    }


def timeline_items(events, symbol):
    timeline = []
    for ev in reversed(events):
        item = {
            "event_id": ev["event_id"], "kind": ev["kind"],
            "time": event_time(ev),
            "summary": event_summary(symbol, ev),
        }
        timeline.append(item)
    return timeline


def _card_identity(v):
    plan, draft, metadata = v["plan"], v["draft"], v["metadata"]
    return {
        "plan_id": plan["id"],
        "revision": plan["revision"],
        "symbol": v["symbol"],
        "conid": draft.conid,
        "instrument": draft.instrument,
        "direction": draft.direction,
        "horizon": draft.horizon,
        "playbook": draft.playbook,
        "right": metadata.get("right") if metadata else None,
        "expiry": metadata.get("expiry") if metadata else None,
        "strike": metadata.get("strike") if metadata else None,
    }


def _protection_warning(draft, ctx):
    open_qty = ctx["open_qty"]
    if draft.instrument != "stock" or open_qty <= 0:
        return None
    protected_qty = sum((Decimal(str(o.quantity)) for o in ctx["open_stops"]), Decimal(0))
    if protected_qty == open_qty:
        return None
    if protected_qty <= 0:
        return f"No active protective stop covering {open_qty} open shares."
    return f"Stop protection mismatch: {protected_qty} of {open_qty} open shares covered by active stops."


def _r_ratio(amount: Decimal | None, planned_risk: Decimal) -> float | None:
    if amount is None or planned_risk <= 0:
        return None
    return round(float(amount / planned_risk), 2)


def _open_risk_at_stop(draft, ctx, avg_entry, current_stop) -> Decimal:
    open_qty = ctx["open_qty"]
    if open_qty <= 0 or avg_entry is None:
        return Decimal(0)
    if draft.instrument == "option":
        return avg_entry * open_qty * ctx["multiplier"]
    if current_stop is None:
        return Decimal(0)
    per_share = (current_stop - avg_entry) if draft.direction == "short" else (avg_entry - current_stop)
    return max(Decimal(0), per_share * open_qty * ctx["multiplier"])


def _card_position(v):
    ctx, draft, metadata = v["ctx"], v["draft"], v["metadata"]
    avg_entry, current_px = v["avg_entry"], v["current_px"]
    realized_pnl, unrealized_pnl, total_pnl = v["realized_pnl"], v["unrealized_pnl"], v["total_pnl"]
    current_stop = v["current_stop"]
    risk_r = draft.risk_budget
    open_risk = _open_risk_at_stop(draft, ctx, avg_entry, current_stop)
    return {
        "status": v["status"],
        "planned_quantity": str(v["planned_qty"]),
        "filled_quantity": str(ctx["bought"]),
        "unfilled_quantity": str(v["unfilled_qty"]),
        "open_quantity": str(ctx["open_qty"]),
        "sold_quantity": str(ctx["sold"]),
        "avg_entry": f"{avg_entry:.2f}" if avg_entry is not None else None,
        "current_price": f"{current_px:.2f}" if current_px is not None else None,
        "market_data_type": v["mdt"],
        "realized_pnl": f"{realized_pnl:.2f}",
        "unrealized_pnl": f"{unrealized_pnl:.2f}" if unrealized_pnl is not None else None,
        "total_pnl": f"{total_pnl:.2f}" if total_pnl is not None else None,
        "r_multiple": _r_ratio(total_pnl, risk_r),
        "unrealized_r": _r_ratio(unrealized_pnl, risk_r),
        "realized_r": _r_ratio(realized_pnl, risk_r),
        "open_risk_at_stop": f"{open_risk:.2f}",
        "current_stop": f"{current_stop:.2f}" if current_stop is not None else None,
        "min_tick": str(metadata.get("min_tick")) if metadata and metadata.get("min_tick") else "0.01",
        "stop_order_ids": [o.order_id for o in ctx["open_stops"]],
        "protection_warning": _protection_warning(draft, ctx),
    }


def _card_controls(v):
    ctx, draft = v["ctx"], v["draft"]
    worst_case = v["worst_case"]
    return {
        "can_modify_stop": ctx["can_modify_stop"],
        "stop_modify_reason": ctx["stop_modify_reason"],
        "can_tighten": ctx["can_modify_stop"],
        "can_stop_to_entry": v["can_stop_to_entry"],
        "can_widen": bool(ctx["can_modify_stop"] and not v["lock_reasons"]),
        "can_exit": bool(v["connected"] and ctx["open_qty"] > 0),
        "can_partial_trim": bool(v["connected"] and draft.instrument == "stock" and ctx["open_qty"] >= 2),
        "can_pyramid_add": bool(
            v["connected"] and draft.instrument == "stock" and ctx["open_qty"] > 0
            and v["avg_entry"] is not None and v["current_stop"] is not None
            and (v["current_stop"] <= v["avg_entry"] if draft.direction == "short" else v["current_stop"] >= v["avg_entry"])
        ),
        "can_cancel_armed": bool(v["connected"] and bool(ctx["open_entries"]) and ctx["bought"] == 0),
        "worst_case": f"{worst_case:.2f}" if worst_case is not None else None,
        "worst_case_note": v["worst_case_note"],
        "planned_risk": str(draft.risk_budget),
    }


def _card_targets(v):
    ctx, draft = v["ctx"], v["draft"]
    time_exit_leg = next((l for l in ctx["submitted_legs"] if l.get("time_condition")), None)
    return {
        "targets": [
            {
                "index": i,
                "price": str(t),
                "filled": bool(i == 0 and ctx["t1_sold"] > 0),
            }
            for i, t in enumerate(draft.targets)
        ],
        "time_exit": time_exit_leg.get("time_condition") if time_exit_leg else None,
        "partial_fill": v["partial_fill"],
        "target1_fork": v["target1_fork"],
        "events": v["timeline"],
        "open_orders": v["order_state"]["open_orders"],
    }


def build_trade_card(v):
    return {**_card_identity(v), **_card_position(v), **_card_controls(v), **_card_targets(v)}

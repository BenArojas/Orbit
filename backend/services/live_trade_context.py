"""Live trade context: fills, open legs, current stop, and stop-modify eligibility."""
import json
from decimal import Decimal

from models.live_options import OptionPosition
from models.plan_engine import PlanDraft
from services.live_order_roles import is_stop_role, is_target_role
from services.plan_store import PlanConflict
from services.plan_values import is_entry_role, number


def _summarize_fills(executions, leg_by_ref, multiplier, *, direction: str = "long"):
    entry_side = "SLD" if direction == "short" else "BOT"
    exit_side = "BOT" if direction == "short" else "SLD"
    entered = Decimal(0)
    exited = Decimal(0)
    entry_cost = Decimal(0)
    exit_cash = Decimal(0)
    fees = Decimal(0)
    t1_sold = Decimal(0)
    t1_price = None
    t1_at = None
    for fill in executions:
        qty = number(fill["quantity"])
        px = number(fill["price"])
        if fill.get("side") == entry_side:
            entered += qty
            entry_cost += qty * px
        elif fill.get("side") == exit_side:
            exited += qty
            exit_cash += qty * px * multiplier
            leg = leg_by_ref.get(fill["order_ref"])
            if leg and leg["role"] == "lot0_target":
                t1_sold += qty
                t1_price = px
                t1_at = fill.get("executed_at")
        comm = fill.get("commission")
        if comm and comm.get("currency") == "USD":
            fees += number(comm["amount"])
    return {"bought": entered, "sold": exited, "buy_cost": entry_cost, "realized_cash": exit_cash,
            "fees": fees, "t1_sold": t1_sold, "t1_price": t1_price, "t1_at": t1_at}


def _open_legs_by_role(open_orders, leg_by_ref):
    return (
        [o for o in open_orders if o.order_ref in leg_by_ref and is_entry_role(leg_by_ref[o.order_ref]["role"])],
        [o for o in open_orders if o.order_ref in leg_by_ref and is_stop_role(leg_by_ref[o.order_ref]["role"])],
        [o for o in open_orders if o.order_ref in leg_by_ref and is_target_role(leg_by_ref[o.order_ref]["role"])],
    )


def _resolve_current_stop(open_stops, events, draft):
    # Determine active stop price from live open stop orders, latest stop event, or plan draft.
    current_stop = None
    if open_stops:
        stop_prices = [number(o.stop_price) for o in open_stops if o.stop_price is not None]
        if stop_prices:
            current_stop = min(stop_prices)
    if current_stop is None:
        for ev in reversed(events):
            if ev["kind"] in {"stop_tightened", "stop_to_entry", "stop_widened"} and ev["payload"].get("new_stop"):
                current_stop = number(ev["payload"]["new_stop"])
                break
    if current_stop is None and draft.stop is not None:
        current_stop = draft.stop
    return current_stop


def _stop_modify_reason(draft, connected, open_qty, open_stops):
    # Check parent-linked stop modify support: explicit standalone OCA is refused (error 10326).
    if draft.instrument == "option":
        return "Options have no automatic stop; exit manually."
    if not connected:
        return "Gateway is disconnected. Stops resting at IBKR cannot be changed until reconnect."
    if open_qty <= 0:
        return "No open shares to protect."
    if not open_stops:
        return "No open protective stop order found at IBKR."
    if any((not getattr(o, "parent_id", None)) and getattr(o, "oca_group", None) for o in open_stops):
        return "Explicit OCA stop modification is disabled (IBKR error 10326)."
    return None


async def _plan_executions(db, all_refs):
    executions = [
        e for e in await db.broker_executions()
        if e.get("order_ref") in all_refs
    ]
    executions.sort(key=lambda e: (e.get("executed_at") or "", e.get("execution_id") or ""))
    return executions


def _fill_context(draft, executions, leg_by_ref, option_position):
    multiplier = Decimal(100) if draft.instrument in {"option", "option_spread"} else Decimal(1)
    fills = _summarize_fills(executions, leg_by_ref, multiplier, direction=draft.direction)
    bought, sold = fills["bought"], fills["sold"]
    avg_entry = fills["buy_cost"] / bought if bought > 0 else None
    open_qty = max(Decimal(0), bought - sold)
    gross = Decimal(0)
    if avg_entry is not None and sold > 0:
        gross = fills["realized_cash"] - avg_entry * sold * multiplier
        if draft.direction == "short":
            gross = -gross
    realized_pnl = gross - fills["fees"]
    if option_position is not None:
        bought, sold = option_position.entered, option_position.exited
        avg_entry, open_qty = option_position.entry_debit, option_position.quantity or Decimal(0)
        realized_pnl = option_position.realized_pnl or Decimal(0)
    return {
        "multiplier": multiplier, "bought": bought, "sold": sold, "open_qty": open_qty, "avg_entry": avg_entry,
        "realized_pnl": realized_pnl, "t1_sold": fills["t1_sold"], "t1_price": fills["t1_price"], "t1_at": fills["t1_at"],
    }


async def build_trade_context(engine, db, adapter, plan_id, connected_fn, *, option_position: OptionPosition | None = None):
    plan = await engine.plan(plan_id)
    draft = PlanDraft.model_validate(plan["draft"])
    orders = await db.engine_plan_orders(plan_id)
    submitted_legs = [json.loads(o["payload"]) for o in orders if o["submitted"]]
    if not submitted_legs:
        raise PlanConflict("This plan has not been submitted to the broker")
    events = await db.engine_plan_events(plan_id)
    all_refs = {leg["order_ref"] for leg in submitted_legs}
    leg_by_ref = {leg["order_ref"]: leg for leg in submitted_legs}
    executions = await _plan_executions(db, all_refs)
    fill_context = _fill_context(draft, executions, leg_by_ref, option_position)
    planned_qty = sum((Decimal(leg["quantity"]) for leg in submitted_legs if is_entry_role(leg["role"])), Decimal(0))

    connected = connected_fn()
    recon = adapter.get_reconciliation() if connected else None
    open_orders = [
        o for o in (getattr(recon, "open_orders", []) if recon else [])
        if o.order_ref in all_refs
    ]
    open_entries, open_stops, open_targets = _open_legs_by_role(open_orders, leg_by_ref)
    current_stop = _resolve_current_stop(open_stops, events, draft)
    stop_modify_reason = _stop_modify_reason(draft, connected, fill_context["open_qty"], open_stops)

    return {
        "plan": plan, "draft": draft, "submitted_legs": submitted_legs, "leg_by_ref": leg_by_ref,
        "all_refs": all_refs, "events": events, "executions": executions, **fill_context,
        "planned_qty": planned_qty, "current_stop": current_stop,
        "open_orders": open_orders, "open_entries": open_entries, "open_stops": open_stops,
        "open_targets": open_targets,
        "connected": connected, "can_modify_stop": stop_modify_reason is None,
        "stop_modify_reason": stop_modify_reason,
    }

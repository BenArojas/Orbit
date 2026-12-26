"""Armed-entry cancel and armed guardrail enforcement."""
import json
from datetime import datetime, timedelta
from uuid import uuid4

from exceptions import IBKRConnectionError
from models.plan_engine import PlanDraft
from services.plan_packaging import session_bounds
from services.plan_store import PlanConflict
from services.plan_values import ET, is_entry_role, number
from services.tws_account_scope import verify_trading_identity


def _disconnected_report(now, disconnected):
    return {
        "checked_at": now.isoformat(), "connected": False, "canceled": [],
        "disconnected_plans": disconnected,
        "message": "Gateway is disconnected. Armed orders at IBKR cannot be canceled until Orbit reconnects." if disconnected else None,
    }


def _global_blocks(adapter, ledger, policy, bounds, now):
    blocks = []
    if getattr(adapter, "_kill_switch_active", False):
        blocks.append("kill_switch_active")
    if ledger["incomplete"]:
        blocks.append("unresolved_executions_or_commissions")
    if number(ledger["realized_loss_today"]) >= policy.daily_loss_limit:
        blocks.append("daily_loss")
    if ledger["cooldown_until"] and datetime.fromisoformat(ledger["cooldown_until"]) > now:
        blocks.append("cooldown")
    if bounds is None or not bounds[0] <= now < bounds[1]:
        blocks.append("outside_regular_hours")
    return blocks


def _plan_blocks(draft, plan, policy, bounds, now, global_blocks):
    blocks = list(global_blocks)
    if draft.risk_budget > policy.max_risk:
        blocks.append("max_risk")
    if draft.entry_expires_at and draft.entry_expires_at <= now:
        blocks.append("entry_expired")
    if draft.horizon == "intraday" and datetime.fromisoformat(plan["created_at"]).astimezone(ET).date() != now.astimezone(ET).date():
        blocks.append("intraday_plan_needs_today_revision")
    if draft.horizon == "intraday" and bounds and now >= bounds[1] - timedelta(minutes=5):
        blocks.append("time_exit_reached")
    return blocks


def _submitted_entry_refs(orders):
    return {
        json.loads(o["payload"])["order_ref"]
        for o in orders if o["submitted"] and is_entry_role(json.loads(o["payload"])["role"])
    }


async def cancel_armed_entry(engine, plan_id, *, reason: str = "owner_cancel", guardrail_reasons=None):
    await engine.plan(plan_id)
    if not engine._adapter_connected():
        raise IBKRConnectionError(
            "Gateway is disconnected. Submitted orders may still be resting at IBKR and Orbit cannot cancel them until it reconnects."
        )
    verify_trading_identity(engine.adapter)
    refresher = getattr(engine.adapter, "refresh_open_orders", None)
    if refresher is not None:
        await refresher()
    orders = await engine.db.engine_plan_orders(plan_id)
    entry_refs = _submitted_entry_refs(orders)
    open_entries = [
        o for o in getattr(engine.adapter.get_reconciliation(), "open_orders", [])
        if o.order_ref in entry_refs
    ]
    if not open_entries:
        raise PlanConflict("No open armed entry order to cancel for this plan.")
    canceled = [
        engine.adapter.cancel_engine_order(order.order_id, expected_order_ref=order.order_ref)
        for order in open_entries
    ]
    kind = "guardrail_canceled" if guardrail_reasons else "entry_canceled"
    await engine.db.record_engine_event(
        f"{kind}:{plan_id}:{uuid4().hex}", plan_id, kind,
        {"reason": reason, "guardrail_reasons": list(guardrail_reasons or []),
         "canceled": canceled, "at": engine.now().isoformat()},
    )
    return {"plan_id": plan_id, "canceled": canceled, "order_state": await engine.plan_order_status(plan_id)}


async def enforce_armed_guardrails(engine):
    now = engine.now()
    plans = await engine.db.engine_plans()
    if not engine._adapter_connected():
        statuses = await engine.plan_order_statuses(plans)
        disconnected = [
            plan["id"] for plan in plans
            if statuses[plan["id"]]["status"] == "disconnected_at_broker"
        ]
        return _disconnected_report(now, disconnected)
    policy = await engine.settings()
    ledger = await engine.reconcile()
    bounds = session_bounds(now)
    global_blocks = _global_blocks(engine.adapter, ledger, policy, bounds, now)

    open_orders = getattr(engine.adapter.get_reconciliation(), "open_orders", [])
    open_refs = {o.order_ref for o in open_orders}
    executions = await engine.db.broker_executions()
    filled_refs = {e.get("order_ref") for e in executions}
    orders_by_plan = await engine.db.all_engine_orders_by_plan()
    canceled = []
    for plan in plans:
        orders = orders_by_plan.get(plan["id"], ())
        entry_refs = _submitted_entry_refs(orders)
        if not (entry_refs & open_refs):
            continue
        if entry_refs & filled_refs:
            continue  # Partially filled remainder requires explicit owner action, not silent auto-cancel.
        draft = PlanDraft.model_validate(plan["draft"])
        blocks = _plan_blocks(draft, plan, policy, bounds, now, global_blocks)
        if blocks:
            result = await engine.cancel_armed_entry(plan["id"], reason="guardrail_trip", guardrail_reasons=blocks)
            canceled.append({"plan_id": plan["id"], "reasons": blocks, "canceled": result["canceled"]})
    return {"checked_at": now.isoformat(), "connected": True, "canceled": canceled, "disconnected_plans": []}

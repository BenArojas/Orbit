"""Broker-reconciled plan order status with truthful disconnected/interrupted states."""
import json
from decimal import Decimal

from domain.option_positions import reconcile_option
from services.live_options import load_exit_scope
from services.plan_values import is_entry_role, number


def _unsubmitted_state(engine):
    return {
        "status": "not_submitted", "connected": engine._adapter_connected(), "can_cancel": False,
        "open_orders": [], "at_broker_refs": [], "guardrail_reasons": [], "message": None,
    }


def _disconnected_state(all_refs):
    return {
        "status": "disconnected_at_broker", "connected": False, "can_cancel": False,
        "open_orders": [], "at_broker_refs": sorted(all_refs), "guardrail_reasons": [],
        "message": "Gateway is disconnected. Submitted orders may still be resting at IBKR; Orbit cannot cancel or verify them until it reconnects.",
    }


async def _heal_interrupted_submission(engine, plan_id, latest_sub, open_orders, executions, refresh):
    sub_rev = latest_sub["payload"]["revision"]
    if open_orders or executions:
        await engine.db.finalize_engine_submission(
            latest_sub["event_id"], plan_id, sub_rev, "reconciled_submitted",
            {"reconciled_open_orders": open_orders, "reconciled_executions": len(executions)},
        )
        latest_sub["payload"]["status"] = "reconciled_submitted"
    elif refresh:
        await engine.db.finalize_engine_submission(
            latest_sub["event_id"], plan_id, sub_rev, "interrupted_reconciled_none",
            {"reconciled_open_orders": [], "reconciled_executions": 0},
        )
        latest_sub["payload"]["status"] = "interrupted_reconciled_none"


def _live_state(open_entry_orders, bought, sold, open_orders, all_refs):
    if open_entry_orders:
        status = "partially_filled" if bought > 0 else "armed"
        message = (
            f"Partially filled ({bought} filled); remaining armed entry can be canceled."
            if bought > 0 else "Armed at IBKR paper account. Cancel armed entry is one click."
        )
        return {
            "status": status, "connected": True, "can_cancel": True, "open_orders": open_orders,
            "at_broker_refs": sorted(all_refs), "guardrail_reasons": [], "message": message,
        }
    if bought > sold:
        return {
            "status": "open", "connected": True, "can_cancel": False, "open_orders": open_orders,
            "at_broker_refs": sorted(all_refs), "guardrail_reasons": [],
            "message": f"Position open ({bought - sold} remaining).",
        }
    if bought > 0 and bought == sold:
        return {
            "status": "closed", "connected": True, "can_cancel": False, "open_orders": open_orders,
            "at_broker_refs": sorted(all_refs), "guardrail_reasons": [], "message": "Trade closed.",
        }
    return None


def _terminal_state(events, latest_sub, open_orders, all_refs):
    sub_index = max((i for i, e in enumerate(events) if e["kind"] == "submission"), default=-1)
    post_cancels = [e for i, e in enumerate(events) if i > sub_index and e["kind"] in {"entry_canceled", "guardrail_canceled"}]
    latest_cancel = post_cancels[-1] if post_cancels else None

    if latest_cancel and latest_cancel["kind"] == "guardrail_canceled":
        reasons = latest_cancel["payload"].get("guardrail_reasons", [])
        return {
            "status": "guardrail_canceled", "connected": True, "can_cancel": False, "open_orders": [],
            "at_broker_refs": sorted(all_refs), "guardrail_reasons": reasons,
            "message": "Armed entry was canceled automatically because a guardrail tripped.",
        }
    if latest_cancel and latest_cancel["kind"] == "entry_canceled":
        return {
            "status": "canceled", "connected": True, "can_cancel": False, "open_orders": [],
            "at_broker_refs": sorted(all_refs), "guardrail_reasons": [],
            "message": "Armed entry canceled.",
        }
    sub_status = latest_sub["payload"].get("status") if latest_sub else None
    if sub_status in {"in_flight", "interrupted"}:
        return {
            "status": "interrupted", "connected": True, "can_cancel": False, "open_orders": [],
            "at_broker_refs": sorted(all_refs), "guardrail_reasons": [],
            "message": "Submission was interrupted. Refresh order status to reconcile with IBKR before taking action.",
        }
    if sub_status == "interrupted_reconciled_none":
        return {
            "status": "interrupted_reconciled_none", "connected": True, "can_cancel": False, "open_orders": [],
            "at_broker_refs": sorted(all_refs), "guardrail_reasons": [],
            "message": "Reconciled after interruption: no open orders or fills were found at IBKR. Review a fresh plan if you still want to trade.",
        }
    return {
        "status": "inactive", "connected": True, "can_cancel": False, "open_orders": open_orders,
        "at_broker_refs": sorted(all_refs), "guardrail_reasons": [], "message": "No open entry orders remain at IBKR.",
    }


async def order_status(engine, plan_id, *, refresh: bool = False):
    plan = await engine.plan(plan_id)
    orders = await engine.db.engine_plan_orders(plan_id)
    events = await engine.db.engine_plan_events(plan_id)
    submitted_rows = [o for o in orders if o["submitted"]]
    sub_events = [e for e in events if e["kind"] == "submission"]
    latest_sub = sub_events[-1] if sub_events else None
    active_sub = latest_sub and latest_sub["payload"].get("status") != "rejected"
    if not submitted_rows and not active_sub:
        return _unsubmitted_state(engine)
    submitted_legs = [json.loads(o["payload"]) for o in submitted_rows]
    all_refs = {leg["order_ref"] for leg in submitted_legs}
    entry_refs = {leg["order_ref"] for leg in submitted_legs if is_entry_role(leg["role"])}
    if not engine._adapter_connected():
        return _disconnected_state(all_refs)
    if refresh:
        refresher = getattr(engine.adapter, "refresh_open_orders", None)
        if refresher is not None:
            await refresher()
        await engine.reconcile()
    recon = engine.adapter.get_reconciliation()
    open_orders = [
        {"order_id": o.order_id, "order_ref": o.order_ref, "status": o.status,
         "side": o.side, "quantity": o.quantity, "order_type": o.order_type}
        for o in getattr(recon, "open_orders", []) if o.order_ref in all_refs
    ]
    open_entry_orders = [o for o in open_orders if o["order_ref"] in entry_refs]
    executions = [e for e in await engine.db.broker_executions() if e.get("order_ref") in all_refs]
    if latest_sub and latest_sub["payload"].get("status") in {"in_flight", "interrupted"}:
        await _heal_interrupted_submission(engine, plan_id, latest_sub, open_orders, executions, refresh)
    live = await _read_live_state(engine, plan, open_entry_orders, open_orders, all_refs, executions)
    if live is not None:
        return live
    return _terminal_state(events, latest_sub, open_orders, all_refs)


async def _read_live_state(engine, plan, open_entry_orders, open_orders, all_refs, executions):
    if plan["draft"].get("instrument") in {"option", "option_spread"}:
        scope = await load_exit_scope(engine)
        evidence = scope.position_evidence.get(plan["id"])
        if evidence is not None:
            position = reconcile_option(evidence)
            if position.state in {"check_positions", "disconnected_at_broker"}:
                return {**_disconnected_state(all_refs), "status": position.state,
                        "connected": engine._adapter_connected(), "open_orders": open_orders,
                        "message": position.attention_reason}
            return _live_state(open_entry_orders, position.entered, position.exited, open_orders, all_refs)
    bought = sum((number(e["quantity"]) for e in executions if e.get("side") == "BOT"), Decimal(0))
    sold = sum((number(e["quantity"]) for e in executions if e.get("side") == "SLD"), Decimal(0))
    return _live_state(open_entry_orders, bought, sold, open_orders, all_refs)

"""Human-confirmed paper submission with idempotency claims and interruption recovery."""
from exceptions import IBKRError
from services.plan_errors import PlanBlockedError, PlanSubmissionInterruptedError
from services.plan_store import PlanConflict
from services.tws_errors import EngineSubmissionInterruptedError, TwsPlaceOrderGuardError


async def _replay_existing(engine, plan, plan_id, idempotency_key, existing):
    if existing.get("status") in {"submitted", "reconciled_submitted"}:
        return {
            "plan": plan, "legs": existing.get("broker_legs", existing.get("legs", [])),
            "idempotency_key": idempotency_key, "duplicate": True,
            "order_state": await engine.plan_order_status(plan_id),
        }
    if existing.get("status") in {"in_flight", "interrupted"}:
        state = await engine.plan_order_status(plan_id, refresh=engine._adapter_connected())
        if state["status"] in {"armed", "partially_filled", "open", "closed"}:
            return {
                "plan": plan, "legs": state["open_orders"],
                "idempotency_key": idempotency_key, "duplicate": True, "order_state": state,
            }
        if state["status"] == "disconnected_at_broker":
            raise PlanSubmissionInterruptedError(
                "Submission was interrupted while Gateway was disconnected. Reconnect to reconcile before retrying; nothing new was sent.",
                order_state=state,
            )
        raise PlanConflict("Previous submission attempt was interrupted and reconciled with no live broker orders. Create a fresh plan to retry.")
    return None


async def _send_claimed(engine, claim, plan, draft, metadata, size, legs, revision, idempotency_key):
    try:
        broker_legs = await engine.adapter.submit_engine_package(conid=draft.conid, metadata=metadata, legs=legs)
    except TwsPlaceOrderGuardError as exc:
        await engine.db.finalize_engine_submission(
            claim["event_id"], plan["id"], revision, "rejected", {"error": exc.error_code}, release_orders=True,
        )
        raise
    except (EngineSubmissionInterruptedError, IBKRError, TimeoutError, OSError, RuntimeError) as exc:
        await engine.db.finalize_engine_submission(
            claim["event_id"], plan["id"], revision, "interrupted",
            {"error": str(exc), "sent_refs": getattr(exc, "sent_refs", [])},
            release_orders=False,
        )
        state = await engine.plan_order_status(plan["id"])
        raise PlanSubmissionInterruptedError(
            "Submission was interrupted. Reconnect Gateway to reconcile order status at IBKR; nothing else was sent.",
            order_state=state,
        ) from None

    await engine.db.finalize_engine_submission(
        claim["event_id"], plan["id"], revision, "submitted",
        {"broker_legs": broker_legs, "submitted_at": engine.now().isoformat()},
        release_orders=False,
    )
    return {
        "plan": plan, "sizing": size, "legs": broker_legs,
        "idempotency_key": idempotency_key, "duplicate": False,
        "order_state": await engine.plan_order_status(plan["id"]),
    }


async def submit_plan(engine, plan_id, revision, idempotency_key):
    plan = await engine.plan(plan_id, revision)
    existing_events = [
        e for e in await engine.db.engine_plan_events(plan_id)
        if e["kind"] == "submission"
        and e["payload"].get("revision") == revision
        and e["payload"].get("idempotency_key") == idempotency_key
    ]
    if existing_events:
        replayed = await _replay_existing(engine, plan, plan_id, idempotency_key, existing_events[-1]["payload"])
        if replayed is not None:
            return replayed

    plan, draft, metadata, size, legs, reasons, account_hash, evaluation = await engine._evaluate_plan(
        plan_id, revision, register_orders=False,
    )
    if reasons:
        raise PlanBlockedError(reasons, evaluation)
    if not legs:
        raise PlanBlockedError(["risk_budget_too_small"], evaluation)

    # Belt-and-suspenders check against already-live broker orders for this plan.
    existing_open = {
        o.order_ref for o in getattr(engine.adapter.get_reconciliation(), "open_orders", [])
    }
    if any(leg["order_ref"] in existing_open for leg in legs):
        raise PlanConflict("Broker already has open orders for this plan; reconcile its status.")

    claim = await engine.db.claim_engine_submission(plan_id, revision, legs, account_hash, idempotency_key)
    if claim["action"] == "existing":
        ev = claim["event"]
        if ev.get("status") in {"submitted", "reconciled_submitted"}:
            return {
                "plan": plan, "legs": ev.get("broker_legs", ev.get("legs", [])),
                "idempotency_key": idempotency_key, "duplicate": True,
                "order_state": await engine.plan_order_status(plan_id),
            }
        raise PlanConflict("This submission key is already recorded; reconcile status before retrying.")

    return await _send_claimed(engine, claim, plan, draft, metadata, size, legs, revision, idempotency_key)

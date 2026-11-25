"""Read-only watch status, shared by manual snapshots and streamed quotes."""
from contextlib import aclosing
from typing import AsyncIterator

from models.plan_engine import PlanDraft
from models.tws_execution_assistant import QuoteSnapshot
from services.latency_trace import latency_enabled
from services.market_data_quality import quote_quality
from services.plan_packaging import session_bounds
from services.plan_store import PlanConflict
from services.plan_values import number


async def watch_plan(engine, plan_id: str, revision: int | None = None):
    plan = await engine.plan(plan_id, revision)
    draft = PlanDraft.model_validate(plan["draft"])
    if not draft.watching:
        raise PlanConflict("This plan is not being watched")
    return plan, draft


def _status(draft, quote, chase, now, revision: int) -> dict:
    quality = quote_quality(quote.received_at, quote.market_data_type, quote.bid, quote.ask, now=now)
    reference = draft.trigger or draft.entry
    status, distance = "unavailable", None
    if quality["entry_data_eligible"]:
        ask = number(quote.ask)
        distance = reference - ask
        status = ("past_limit" if ask > draft.entry else "at_entry" if ask >= reference else
                  "near" if distance <= chase else "waiting")
    bounds = session_bounds(now)
    return {"revision": revision, "status": status, "distance": str(distance) if distance is not None else None,
            "reference": str(reference), "near_threshold": str(chase), "checked_at": now.isoformat(),
            "market_data_type": quote.market_data_type, "quote": quality,
            "regular_hours": bool(bounds and bounds[0] <= now < bounds[1]), "order_submission": False}


async def watch_status(engine, plan_id: str) -> dict:
    plan, draft = await watch_plan(engine, plan_id)
    metadata = await engine.adapter.contract_metadata(draft.conid)
    quote = await engine.adapter.get_quote(draft.conid, contract_info=metadata)
    chase = (await engine.settings()).chase
    await watch_plan(engine, plan_id, plan["revision"])
    return _status(draft, quote, chase, engine.now(), plan["revision"])


async def watch_updates(engine, plan_id: str, revision: int) -> AsyncIterator[dict]:
    _, draft = await watch_plan(engine, plan_id, revision)
    metadata = await engine.adapter.contract_metadata(draft.conid)
    measured = latency_enabled()
    async with aclosing(engine.adapter.watch_quotes(draft.conid, contract_info=metadata)) as ticks:
        async for tick in ticks:
            chase = (await engine.settings()).chase
            await watch_plan(engine, plan_id, revision)
            quote = QuoteSnapshot()
            if tick is not None:
                event = tick.event
                quote = QuoteSnapshot(received_at=event.received_at, market_data_type=event.entitlement,
                                      bid=event.bid, ask=event.ask)
            update = {"snapshot": _status(draft, quote, chase, engine.now(), revision)}
            if measured and tick is not None:
                update["timing"] = {"sequence": tick.sequence, "callback_ms": tick.callback_ns / 1e6}
            yield update

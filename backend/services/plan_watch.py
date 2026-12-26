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


async def _attach_option_live(engine, draft: PlanDraft, metadata: dict, snap: dict) -> dict:
    if draft.instrument in ("option", "option_spread") and (draft.option_anchor is not None or draft.spread is not None):
        from services.option_repricing import snapshot_option_live
        snap["option_live"] = await snapshot_option_live(engine, draft, metadata)
    return snap


async def _watch_entry_quote(engine, draft: PlanDraft, metadata: dict):
    quote = await engine.adapter.get_quote(draft.conid, contract_info=metadata)
    if draft.instrument != "option_spread" or draft.spread is None:
        return quote
    from services.plan_preflight import _combo_quote_and_quality
    short_meta = await engine.adapter.contract_metadata(draft.spread.short_conid)
    short_q = await engine.adapter.get_quote(draft.spread.short_conid, contract_info=short_meta)
    combo_q, _ = _combo_quote_and_quality(quote, short_q, engine.now())
    return combo_q


async def watch_status(engine, plan_id: str) -> dict:
    plan, draft = await watch_plan(engine, plan_id)
    metadata = await engine.adapter.contract_metadata(draft.conid)
    quote = await _watch_entry_quote(engine, draft, metadata)
    chase = (await engine.settings()).chase
    await watch_plan(engine, plan_id, plan["revision"])
    snap = _status(draft, quote, chase, engine.now(), plan["revision"])
    return await _attach_option_live(engine, draft, metadata, snap)


async def watch_updates(engine, plan_id: str, revision: int) -> AsyncIterator[dict]:
    _, draft = await watch_plan(engine, plan_id, revision)
    metadata = await engine.adapter.contract_metadata(draft.conid)
    measured = latency_enabled()
    watch_conid = draft.option_anchor.underlying_conid if draft.option_anchor is not None else draft.conid
    watch_meta = await engine.adapter.contract_metadata(watch_conid) if watch_conid != draft.conid else metadata
    async with aclosing(engine.adapter.watch_quotes(watch_conid, contract_info=watch_meta)) as ticks:
        async for tick in ticks:
            chase = (await engine.settings()).chase
            await watch_plan(engine, plan_id, revision)
            quote = QuoteSnapshot()
            if tick is not None and watch_conid == draft.conid and draft.instrument != "option_spread":
                event = tick.event
                quote = QuoteSnapshot(received_at=event.received_at, market_data_type=event.entitlement,
                                      bid=event.bid, ask=event.ask)
            elif watch_conid != draft.conid or draft.instrument == "option_spread":
                quote = await _watch_entry_quote(engine, draft, metadata)
            snap = _status(draft, quote, chase, engine.now(), revision)
            snap = await _attach_option_live(engine, draft, metadata, snap)
            update = {"snapshot": snap}
            if measured and tick is not None:
                update["timing"] = {"sequence": tick.sequence, "callback_ms": tick.callback_ns / 1e6}
            yield update

"""Local event cards. This service neither calls the model nor executes choices."""
import asyncio
import json
from datetime import datetime, timedelta

from exceptions import IBKRError
from services.agent_checkin_rules import CLOCK_SKEW, evaluate_checkin, execution_signals, is_near_stop, volume_signal
from services.agent_thesis_context import read_history
from services.live_snapshot import _collect_orbit_trades
from services.plan_engine import PlanEngine
from services.plan_packaging import session_bounds


class CheckIns:
    def __init__(self):
        self.lock = asyncio.Lock()
        self.near = {}
        self.bars = {}
        self.cache = None


async def list_checkins(state):
    adapter = state.tws_adapter
    if not adapter.is_connected():
        return []
    engine = PlanEngine(state.db, adapter)
    checks = state.agent_checkins
    async with checks.lock:
        now = engine.now()
        if checks.cache and now - checks.cache[0] < timedelta(seconds=3):
            return checks.cache[1]
        items = await _collect(state, engine, checks, now)
        checks.cache = (now, items)
        return items


async def _collect(state, engine, checks, now):
    db, adapter = state.db, state.tws_adapter
    await engine.reconcile()
    plans, execution_events = await _candidate_plans(db, adapter, now)
    trades, *_ = await _collect_orbit_trades(
        engine, db, adapter, plans, True, adapter.is_connected, [],
    )
    items, active = [], set()
    for trade in trades:
        plan_id = trade["plan_id"]
        orders = await db.engine_plan_orders(plan_id)
        roles = {row["order_ref"]: json.loads(row["payload"]).get("role", "") for row in orders}
        signals = list(execution_signals(execution_events[plan_id], roles))
        if trade["can_exit"]:
            active.add(plan_id)
            signals.extend(await _market_signals(state.agent_market, checks, trade, now))
        for kind, event_id, at in signals:
            item = evaluate_checkin(kind, f"{plan_id}:{event_id}", trade, at, engine.now())
            if item:
                items.append(item)
    checks.near = {key: at for key, at in checks.near.items() if key in active}
    checks.bars = {key: value for key, value in checks.bars.items() if key in active}
    return sorted(items, key=lambda item: item.occurred_at, reverse=True)[:12]


async def _candidate_plans(db, adapter, now):
    snapshot = adapter.get_reconciliation()
    held = {p.conid for p in getattr(snapshot, "positions", ()) if p.position > 0}
    recent = now - timedelta(seconds=45)
    plans, executions = [], {}
    for plan in await db.engine_plans():
        events = await db.engine_plan_events(plan["id"])
        fills = [event for event in events if event["kind"] == "execution"
                 and _is_recent(event["payload"].get("executed_at"), recent, now)]
        if fills or plan["draft"]["conid"] in held:
            plans.append(plan)
            executions[plan["id"]] = fills
    return plans, executions


def _is_recent(value, recent, now):
    try:
        return recent < datetime.fromisoformat(value) <= now + CLOCK_SKEW
    except (ValueError, TypeError):
        return False


async def _market_signals(reads, checks, trade, now):
    plan_id, conid = trade["plan_id"], trade["conid"]
    bounds, signals = session_bounds(now), []
    if bounds and trade["horizon"] == "intraday":
        checkpoint = bounds[1] - timedelta(minutes=15)
        signals.append(("checkpoint", f"checkpoint:{checkpoint.isoformat()}", checkpoint))
    if not bounds or not bounds[0] <= now < bounds[1]:
        return signals
    try:
        meta = await reads.adapter.contract_metadata(conid)
        quote = await reads.quote_for(conid, meta)
        if is_near_stop(trade, quote):
            at = checks.near.setdefault(plan_id, now)
            signals.append(("near_stop", f"near:{at.isoformat()}", at))
        elif quote["entry_data_eligible"]:
            checks.near.pop(plan_id, None)
    except (IBKRError, ValueError, TimeoutError):
        pass
    slot = int(now.timestamp()) // 300
    if checks.bars.get(plan_id, (None,))[0] != slot:
        checks.bars[plan_id] = (slot, await read_history(reads.data, conid, "1d", "5min"))
    at = volume_signal(checks.bars[plan_id][1], now, bounds)
    if at:
        signals.append(("volume", f"volume:{at.isoformat()}", at))
    return signals

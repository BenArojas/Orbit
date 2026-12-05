"""Track 3 Live trade actions: structural stop presets, trailing stops, partial trim, and adopt holding."""
from __future__ import annotations

import hashlib
from decimal import Decimal
from uuid import uuid4

from domain.stop_presets import compute_trade_stop_presets
from exceptions import IBKRConnectionError
from services.chart_overlays import compute_session_vwap
from services.indicators import IndicatorService
from services.live_market_reads import live_price, tick_for
from services.live_order_roles import is_stop_role
from services.live_trade_context import build_trade_context
from services.plan_analysis import completed_bars
from services.plan_live import _plan_lock
from services.plan_store import PlanConflict
from services.tws_account_scope import verify_trading_identity


def _last_bar_extreme(bars: list[dict], direction: str) -> Decimal | None:
    if not bars:
        return None
    return Decimal(str(bars[-1]["h" if direction == "short" else "l"]))


def _last_ema(bars: list[dict], period: int) -> Decimal | None:
    if len(bars) < period:
        return None
    series = IndicatorService().compute_ema([float(b["c"]) for b in bars], period)
    val = series[-1] if series else None
    return Decimal(str(round(val, 4))) if val is not None else None


async def _safe_bars(data, conid: int, period: str, bar: str) -> list[dict]:
    if data is None:
        return []
    try:
        raw = await data.history_bars(conid, period, bar)
        return raw.get("data", []) if isinstance(raw, dict) else []
    except Exception:
        return []


async def trade_stop_presets(service, plan_id: str) -> dict:
    """Compute 1-click structural stop-tightening presets for an active Orbit trade."""
    ctx = await service._trade_context(plan_id)
    draft = ctx["draft"]
    if draft.instrument != "stock":
        return {"plan_id": plan_id, "presets": []}
    metadata, tick = await tick_for(service.adapter, draft.conid)
    current_px, _ = await live_price(service.adapter, service._connected, draft.conid, metadata)
    bars_5m = await _safe_bars(service.data, draft.conid, "5d", "5min")
    bars_15m = await _safe_bars(service.data, draft.conid, "10d", "15min")
    raw_1d = await _safe_bars(service.data, draft.conid, "3m", "1d")
    bars_1d = completed_bars({"data": raw_1d}, service.engine.now()) if raw_1d else []
    vwap_pts = compute_session_vwap(bars_5m)
    presets = compute_trade_stop_presets(
        direction=draft.direction, tick=tick, current_stop=ctx["current_stop"],
        current_px=current_px, avg_entry=ctx["avg_entry"], initial_stop=draft.stop,
        prior_5m=_last_bar_extreme(bars_5m[:-1] if len(bars_5m) > 1 else bars_5m, draft.direction),
        prior_15m=_last_bar_extreme(bars_15m[:-1] if len(bars_15m) > 1 else bars_15m, draft.direction),
        prior_1d=_last_bar_extreme(bars_1d, draft.direction),
        ema_9=_last_ema(bars_1d or bars_5m, 9), ema_21=_last_ema(bars_1d or bars_5m, 21),
        vwap=Decimal(str(vwap_pts[-1]["value"])) if vwap_pts else None,
    )
    return {"plan_id": plan_id, "presets": presets}


def _assert_trail_does_not_widen(
    *, direction: str, current_stop: Decimal | None, current_px: Decimal | None,
    trail_amount: Decimal | None, trail_percent: Decimal | None,
) -> None:
    if current_stop is None or current_px is None:
        raise PlanConflict("Current price and active stop are required before enabling a trailing stop")
    dist = trail_amount if trail_amount is not None else (current_px * trail_percent / Decimal(100))
    effective = (current_px + dist) if direction == "short" else (current_px - dist)
    widens = (effective > current_stop) if direction == "short" else (effective < current_stop)
    if widens:
        raise PlanConflict("Trailing distance would widen risk beyond your current protective stop")


async def convert_to_trailing_stop(
    service, plan_id: str, *, order_type: str,
    trail_amount: Decimal | None, trail_percent: Decimal | None, limit_offset: Decimal | None,
) -> dict:
    """Convert active parent-linked protective stops to IBKR server-side TRAIL / TRAIL LIMIT."""
    async with _plan_lock(plan_id):
        ctx = await build_trade_context(service.engine, service.db, service.adapter, plan_id, service._connected)
        if not ctx["can_modify_stop"]:
            raise PlanConflict(ctx["stop_modify_reason"] or "Stop cannot be modified")
        metadata, _ = await tick_for(service.adapter, ctx["draft"].conid)
        current_px, _ = await live_price(service.adapter, service._connected, ctx["draft"].conid, metadata)
        _assert_trail_does_not_widen(
            direction=ctx["draft"].direction, current_stop=ctx["current_stop"],
            current_px=current_px, trail_amount=trail_amount, trail_percent=trail_percent,
        )
        modified = [
            service.adapter.modify_engine_stop_trailing(
                o.order_id, expected_order_ref=o.order_ref, order_type=order_type,
                trail_amount=float(trail_amount) if trail_amount is not None else None,
                trail_percent=float(trail_percent) if trail_percent is not None else None,
                limit_offset=float(limit_offset) if limit_offset is not None else None,
            )
            for o in ctx["open_stops"]
        ]
        await service.db.record_engine_event(
            f"trail:{plan_id}:{uuid4().hex}", plan_id, "stop_trailing_enabled",
            {"order_type": order_type, "trail_amount": str(trail_amount) if trail_amount is not None else None,
             "trail_percent": str(trail_percent) if trail_percent is not None else None,
             "limit_offset": str(limit_offset) if limit_offset is not None else None,
             "modified": modified, "at": service.engine.now().isoformat()},
        )
        return {"plan_id": plan_id, "order_type": order_type, "modified": modified}


def _allocate_surviving_stops(open_stops: list, surviving_qty: int) -> list[tuple[object, int]]:
    """Allocate surviving_qty across open stops without exceeding surviving_qty."""
    remaining = surviving_qty
    allocations: list[tuple[object, int]] = []
    for order in open_stops:
        current = int(Decimal(str(order.quantity)))
        alloc = min(current, remaining)
        allocations.append((order, alloc))
        remaining -= alloc
    if remaining > 0 and allocations:
        last_order, last_alloc = allocations[-1]
        allocations[-1] = (last_order, last_alloc + remaining)
    return allocations


def _validate_trim_context(ctx: dict, fraction: str) -> tuple[int, int]:
    if not ctx["connected"]:
        raise IBKRConnectionError("Gateway is disconnected. Orbit cannot submit a partial trim.")
    if ctx["draft"].instrument != "stock":
        raise PlanConflict("Partial trim with stop resize is supported for stock trades only")
    open_qty = int(ctx["open_qty"])
    if open_qty < 2:
        raise PlanConflict("Need at least 2 open shares to perform a partial trim")
    if any(
        e["kind"] == "partial_trim"
        and e["payload"].get("open_qty_at_trim") == str(ctx["open_qty"])
        and e["payload"].get("sold_at_trim") == str(ctx["sold"])
        for e in ctx["events"]
    ):
        raise PlanConflict("A partial trim for this open quantity is already pending broker reconciliation")
    trim_qty = min(open_qty - 1, max(1, int(Decimal(open_qty) * Decimal(fraction))))
    return trim_qty, open_qty - trim_qty


def _resize_stops_for_trim(adapter, open_stops: list, surviving_qty: int) -> tuple[list[dict], int]:
    resized: list[dict] = []
    covered = 0
    for order, target_qty in _allocate_surviving_stops(open_stops, surviving_qty):
        if target_qty <= 0:
            adapter.cancel_engine_order(order.order_id, expected_order_ref=order.order_ref)
            resized.append({"order_id": order.order_id, "order_ref": order.order_ref, "quantity": 0, "status": "canceled"})
        else:
            resized.append(adapter.modify_engine_stop_quantity(
                order.order_id, expected_order_ref=order.order_ref, new_quantity=float(target_qty),
            ))
            covered += target_qty
    return resized, covered


async def partial_trim(service, plan_id: str, fraction: str) -> dict:
    """Trim 25% or 50% of an open stock position, cancel oversized sibling exits, and resize stops."""
    async with _plan_lock(plan_id):
        ctx = await build_trade_context(service.engine, service.db, service.adapter, plan_id, service._connected)
        trim_qty, surviving_qty = _validate_trim_context(ctx, fraction)
        verify_trading_identity(service.adapter)
        draft = ctx["draft"]
        metadata = await service.adapter.contract_metadata(draft.conid)
        prior_trims = sum(1 for ref in ctx["all_refs"] if ":trim" in ref)
        order_ref = f"ORBIT:P2:{plan_id}:{ctx['plan']['revision']}:trim{prior_trims + 1}"
        exit_action = "BUY" if draft.direction == "short" else "SELL"
        sibling_exit_ids = [
            o.order_id for o in ctx["open_orders"]
            if o.order_ref in ctx["leg_by_ref"] and not is_stop_role(ctx["leg_by_ref"][o.order_ref]["role"])
        ]
        await service.db.register_engine_exit_order(plan_id, ctx["plan"]["revision"], {
            "order_ref": order_ref, "role": "trim", "conid": draft.conid,
            "action": exit_action, "quantity": trim_qty, "order_type": "MKT",
        })
        trim_order = await service.adapter.exit_engine_position(
            conid=draft.conid, metadata=metadata, quantity=float(trim_qty),
            order_ref=order_ref, cancel_order_ids=sibling_exit_ids, action=exit_action,
        )
        resized_stops, covered = _resize_stops_for_trim(service.adapter, ctx["open_stops"], surviving_qty)
        status = "pending_reconcile" if covered == surviving_qty else ("unprotected" if covered == 0 else "mismatch")
        await service.db.record_engine_event(
            f"trim:{plan_id}:{uuid4().hex}", plan_id, "partial_trim",
            {"fraction": fraction, "trimmed_quantity": str(trim_qty), "surviving_quantity": str(surviving_qty),
             "open_qty_at_trim": str(ctx["open_qty"]), "sold_at_trim": str(ctx["sold"]),
             "canceled_sibling_exit_ids": sibling_exit_ids, "trim_order": trim_order,
             "resized_stops": resized_stops, "protection_status": status, "at": service.engine.now().isoformat()},
        )
        return {"plan_id": plan_id, "trimmed_quantity": str(trim_qty), "surviving_quantity": str(surviving_qty),
                "resized_stops": resized_stops, "protection_status": status}


def _find_adoptable_position(recon, conid: int):
    pos = next((p for p in recon.positions if p.conid == conid and p.position > 0), None)
    if pos is None:
        raise KeyError("Holding not found")
    if (pos.sec_type or "STK") != "STK":
        raise PlanConflict("Only stock holdings can be adopted into Orbit")
    if any(o.conid == conid and o.side == "SELL" and o.stop_price is not None for o in recon.open_orders):
        raise PlanConflict("Holding already has an active protective stop order at IBKR")
    return pos


async def adopt_holding(
    service, conid: int, *, stop: Decimal, targets: list[Decimal], horizon: str, playbook: str | None,
) -> dict:
    """Adopt an external IBKR stock holding into Orbit with a protective stop and submitted ledger record."""
    async with _plan_lock(f"adopt:{conid}"):
        if not service._connected():
            raise IBKRConnectionError("Gateway is disconnected.")
        account_id = verify_trading_identity(service.adapter)
        pos = _find_adoptable_position(service.adapter.get_reconciliation(), conid)
        metadata, tick = await tick_for(service.adapter, conid)
        avg_cost = Decimal(str(pos.avg_cost))
        if stop >= avg_cost or any(t <= avg_cost for t in targets):
            raise ValueError("Stop must be below average cost and targets must be above average cost")
        if stop % tick or any(t % tick for t in targets):
            raise ValueError("Stop and targets must align to the broker tick size")
        qty = Decimal(str(pos.position))
        now = service.engine.now()
        plan = await service.db.save_engine_plan({
            "conid": conid, "instrument": "stock", "direction": "long",
            "entry": f"{avg_cost:.2f}", "trigger": None, "stop": f"{stop:.2f}",
            "targets": [f"{t:.2f}" for t in targets], "risk_budget": f"{max(Decimal('1.00'), (avg_cost - stop) * qty):.2f}",
            "horizon": horizon, "entry_expires_at": None, "playbook": playbook, "watching": False,
        }, now=now)
        stop_res = service.adapter.protect_holding_stop(
            conid=conid, metadata=metadata, quantity=float(qty), stop_price=float(stop),
        )
        acct_hash = hashlib.sha256(account_id.encode()).hexdigest()
        await service.db.register_engine_orders(plan["id"], plan["revision"], [{
            "order_ref": stop_res["order_ref"], "role": "lot0_stop", "conid": conid,
            "action": "SELL", "quantity": int(qty), "order_type": "STP", "price": f"{stop:.2f}",
        }], acct_hash)
        await service.db.mark_engine_orders_submitted(plan["id"], plan["revision"], [stop_res["order_ref"]])
        await service.db.record_engine_event(
            f"adopt:{plan['id']}:{uuid4().hex}", plan["id"], "holding_adopted",
            {"conid": conid, "symbol": pos.symbol, "quantity": str(qty), "avg_cost": f"{avg_cost:.2f}",
             "stop": f"{stop:.2f}", "stop_order": stop_res, "at": now.isoformat()},
        )
        return {"plan": plan, "stop_order": stop_res}

"""Phase 6 Live trade management, stop edits, forks, catch-up, holdings, and Orbit-only Flatten all."""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from uuid import uuid4

from exceptions import IBKRConnectionError, IBKRError
from models.plan_engine import PlanDraft
from services.plan_analysis import compare, completed_bars
from services.plan_engine import ET, PlanBlockedError, PlanEngine, is_entry_role, number
from services.plan_store import PlanConflict
from services.tws_broker_adapter import TwsPlaceOrderGuardError

_PLAN_LOCKS: dict[str, asyncio.Lock] = {}


def _plan_lock(plan_id: str) -> asyncio.Lock:
    lock = _PLAN_LOCKS.get(plan_id)
    if lock is None:
        lock = asyncio.Lock()
        _PLAN_LOCKS[plan_id] = lock
    return lock


def _qtick(value: Decimal, tick: Decimal) -> Decimal:
    return (value / tick).quantize(Decimal(1), rounding=ROUND_HALF_UP) * tick


def _is_stop_role(role: str) -> bool:
    return role.endswith("_stop")


def _is_target_role(role: str) -> bool:
    return role.endswith("_target")


def _parse_dte(expiry: str | None, today: date) -> int | None:
    if not expiry or len(expiry) < 8:
        return None
    try:
        exp_date = date(int(expiry[:4]), int(expiry[4:6]), int(expiry[6:8]))
    except ValueError:
        return None
    return (exp_date - today).days


def _classify_working_order(order, held_long_conids: set[int]) -> str:
    if order.side == "SELL" and order.order_type in {"STP", "STP LMT", "TRAIL", "TRAIL LIMIT"} and order.conid in held_long_conids:
        return "protect"
    return "entry"


def _describe_order(order) -> str:
    if order.order_type in {"STP", "STP LMT"} and order.stop_price is not None:
        return f"Stop: {order.side.lower()} {int(order.quantity)} at ${Decimal(str(order.stop_price)):.2f}"
    if order.lmt_price is not None:
        return f"{order.side.capitalize()} {int(order.quantity)} at ${Decimal(str(order.lmt_price)):.2f} limit"
    return f"{order.side.capitalize()} {int(order.quantity)} {order.order_type}"


class LiveTradeService:
    def __init__(self, db, adapter, engine: PlanEngine, data=None) -> None:
        self.db = db
        self.adapter = adapter
        self.engine = engine
        self.data = data

    def _connected(self) -> bool:
        return self.engine._adapter_connected()

    async def _tick_for(self, conid: int) -> tuple[dict, Decimal]:
        metadata = await self.adapter.contract_metadata(conid)
        return metadata, number(metadata.get("min_tick") or "0.01")

    async def _trade_context(self, plan_id: str) -> dict:
        plan = await self.engine.plan(plan_id)
        draft = PlanDraft.model_validate(plan["draft"])
        orders = await self.db.engine_plan_orders(plan_id)
        submitted_legs = [json.loads(o["payload"]) for o in orders if o["submitted"]]
        if not submitted_legs:
            raise PlanConflict("This plan has not been submitted to the broker")
        events = await self.db.engine_plan_events(plan_id)
        all_refs = {leg["order_ref"] for leg in submitted_legs}
        leg_by_ref = {leg["order_ref"]: leg for leg in submitted_legs}
        executions = [
            e for e in await self.db.broker_executions()
            if e.get("order_ref") in all_refs
        ]
        executions.sort(key=lambda e: (e.get("executed_at") or "", e.get("execution_id") or ""))
        multiplier = Decimal(100) if draft.instrument == "option" else Decimal(1)

        bought = Decimal(0)
        sold = Decimal(0)
        buy_cost = Decimal(0)
        realized_cash = Decimal(0)
        fees = Decimal(0)
        t1_sold = Decimal(0)
        t1_price = None
        t1_at = None
        for fill in executions:
            qty = number(fill["quantity"])
            px = number(fill["price"])
            if fill.get("side") == "BOT":
                bought += qty
                buy_cost += qty * px
            elif fill.get("side") == "SLD":
                sold += qty
                realized_cash += qty * px * multiplier
                leg = leg_by_ref.get(fill["order_ref"])
                if leg and leg["role"] == "lot0_target":
                    t1_sold += qty
                    t1_price = px
                    t1_at = fill.get("executed_at")
            comm = fill.get("commission")
            if comm and comm.get("currency") == "USD":
                fees += number(comm["amount"])

        avg_entry = (buy_cost / bought) if bought > 0 else None
        open_qty = max(Decimal(0), bought - sold)
        planned_qty = sum((Decimal(leg["quantity"]) for leg in submitted_legs if is_entry_role(leg["role"])), Decimal(0))
        realized_pnl = (realized_cash - (avg_entry * sold * multiplier) - fees) if (avg_entry is not None and sold > 0) else -fees

        connected = self._connected()
        recon = self.adapter.get_reconciliation() if connected else None
        open_orders = [
            o for o in (getattr(recon, "open_orders", []) if recon else [])
            if o.order_ref in all_refs
        ]
        open_entries = [o for o in open_orders if o.order_ref in leg_by_ref and is_entry_role(leg_by_ref[o.order_ref]["role"])]
        open_stops = [o for o in open_orders if o.order_ref in leg_by_ref and _is_stop_role(leg_by_ref[o.order_ref]["role"])]
        open_targets = [o for o in open_orders if o.order_ref in leg_by_ref and _is_target_role(leg_by_ref[o.order_ref]["role"])]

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

        # Check parent-linked stop modify support: explicit standalone OCA is refused (error 10326).
        stop_modify_reason = None
        if draft.instrument == "option":
            stop_modify_reason = "Options have no automatic stop; exit manually."
        elif not connected:
            stop_modify_reason = "Gateway is disconnected. Stops resting at IBKR cannot be changed until reconnect."
        elif open_qty <= 0:
            stop_modify_reason = "No open shares to protect."
        elif not open_stops:
            stop_modify_reason = "No open protective stop order found at IBKR."
        elif any((not getattr(o, "parent_id", None)) and getattr(o, "oca_group", None) for o in open_stops):
            stop_modify_reason = "Explicit OCA stop modification is disabled (IBKR error 10326)."

        return {
            "plan": plan, "draft": draft, "submitted_legs": submitted_legs, "leg_by_ref": leg_by_ref,
            "all_refs": all_refs, "events": events, "executions": executions, "multiplier": multiplier,
            "bought": bought, "sold": sold, "open_qty": open_qty, "planned_qty": planned_qty,
            "avg_entry": avg_entry, "realized_pnl": realized_pnl, "current_stop": current_stop,
            "open_orders": open_orders, "open_entries": open_entries, "open_stops": open_stops,
            "open_targets": open_targets, "t1_sold": t1_sold, "t1_price": t1_price, "t1_at": t1_at,
            "connected": connected, "can_modify_stop": stop_modify_reason is None,
            "stop_modify_reason": stop_modify_reason,
        }

    async def _live_price(self, conid: int, metadata: dict | None = None) -> tuple[Decimal | None, str]:
        if not self._connected():
            return None, "unknown"
        try:
            quote = await self.adapter.get_quote(conid, contract_info=metadata)
        except (IBKRError, RuntimeError, TimeoutError):
            return None, "unknown"
        for value in (quote.last, quote.bid, quote.ask, quote.close):
            if value is not None:
                try:
                    px = number(value)
                    if px > 0:
                        return px, quote.market_data_type
                except ValueError:
                    pass
        return None, quote.market_data_type

    async def _vs_spy_3m(self, conid: int) -> float | None:
        if self.data is None or not self._connected():
            return None
        try:
            now = self.engine.now()
            spy_id = await self.data.get_conid("SPY", sec_type="STK")
            if spy_id == conid:
                return 0.0
            stock_bars = completed_bars(await self.data.history(conid, "1y", "1d"), now)
            spy_bars = completed_bars(await self.data.history(spy_id, "1y", "1d"), now)
            common = {b["date"] for b in stock_bars} & {b["date"] for b in spy_bars}
            aligned_stock = [b for b in stock_bars if b["date"] in common]
            aligned_spy = [b for b in spy_bars if b["date"] in common]
            res = compare(aligned_stock, aligned_spy)
            period = res["periods"].get("3M", {})
            if period.get("status") == "available":
                return period["point_difference"]
        except (IBKRError, RuntimeError, TimeoutError, ValueError, KeyError):
            return None
        return None

    async def live_snapshot(self) -> dict:
        now = self.engine.now()
        connected = self._connected()
        policy = await self.engine.settings()
        ledger = await self.engine.reconcile() if connected else {
            "trades": [], "unmatched_execution_count": 0, "realized_loss_today": "0",
            "incomplete": False, "cooldown_until": await self.db.engine_cooldown(),
        }
        paper_verified = False
        if connected:
            try:
                self.adapter.assert_paper_identity()
                paper_verified = True
            except TwsPlaceOrderGuardError:
                paper_verified = False

        lock_reasons = []
        if not connected:
            lock_reasons.append("gateway_disconnected")
        if getattr(self.adapter, "_kill_switch_active", False):
            lock_reasons.append("kill_switch_active")
        if number(ledger["realized_loss_today"]) >= policy.daily_loss_limit:
            lock_reasons.append("daily_loss")
        if ledger["cooldown_until"] and datetime.fromisoformat(ledger["cooldown_until"]) > now:
            lock_reasons.append("cooldown")
        if ledger["incomplete"]:
            lock_reasons.append("unresolved_executions_or_commissions")

        plans = await self.db.engine_plans()
        all_orbit_refs: set[str] = set()
        active_orbit_conids: dict[int, Decimal] = {}
        orbit_trades = []
        catch_up_events = []

        for plan in plans:
            orders = await self.db.engine_plan_orders(plan["id"])
            if not any(o["submitted"] for o in orders):
                continue
            ctx = await self._trade_context(plan["id"])
            all_orbit_refs |= ctx["all_refs"]
            draft: PlanDraft = ctx["draft"]

            symbol = str(draft.conid)
            metadata = None
            if connected:
                try:
                    metadata = await self.adapter.contract_metadata(draft.conid)
                    symbol = metadata.get("symbol") or symbol
                except (IBKRError, RuntimeError, TimeoutError):
                    pass

            current_px, mdt = await self._live_price(draft.conid, metadata)
            open_qty = ctx["open_qty"]
            bought = ctx["bought"]
            planned_qty = ctx["planned_qty"]
            avg_entry = ctx["avg_entry"]
            current_stop = ctx["current_stop"]
            realized_pnl = ctx["realized_pnl"]
            multiplier = ctx["multiplier"]

            if open_qty > 0:
                active_orbit_conids[draft.conid] = active_orbit_conids.get(draft.conid, Decimal(0)) + open_qty

            unrealized_pnl = None
            total_pnl = None
            if open_qty > 0 and avg_entry is not None and current_px is not None:
                unrealized_pnl = (current_px - avg_entry) * open_qty * multiplier
                total_pnl = realized_pnl + unrealized_pnl
            elif open_qty == 0 and bought > 0:
                unrealized_pnl = Decimal(0)
                total_pnl = realized_pnl

            worst_case = None
            worst_case_note = "Gaps, slippage, and fees can exceed this estimate."
            if open_qty > 0 and avg_entry is not None:
                if draft.instrument == "option":
                    worst_case = realized_pnl - (avg_entry * open_qty * multiplier)
                    worst_case_note = "Full option premium at risk before fees. Manual exit only; no automatic stop."
                elif current_stop is not None:
                    worst_case = realized_pnl + (current_stop - avg_entry) * open_qty * multiplier
                    worst_case_note = (
                        "At or above entry by plan; gaps or slippage can still lose."
                        if worst_case >= 0 else "If stop is hit; gaps, slippage, and fees can exceed this estimate."
                    )

            unfilled_qty = max(Decimal(0), planned_qty - bought) if ctx["open_entries"] else Decimal(0)
            partial_fill = None
            if bought > 0 and unfilled_qty > 0 and ctx["open_entries"]:
                actual_risk = (
                    (avg_entry - current_stop) * open_qty * multiplier
                    if (draft.instrument == "stock" and avg_entry is not None and current_stop is not None)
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

            # Target 1 fork detection (Scenario 11)
            fork_events = [e for e in ctx["events"] if e["kind"] == "fork_resolved"]
            target1_fork = None
            if len(draft.targets) >= 2 and ctx["t1_sold"] > 0 and open_qty > 0 and not fork_events:
                can_lock = bool(
                    ctx["can_modify_stop"] and avg_entry is not None and current_stop is not None
                    and current_stop < avg_entry and (current_px is None or current_px > avg_entry)
                )
                target1_fork = {
                    "active": True,
                    "target_price": str(ctx["t1_price"] or draft.targets[0]),
                    "sold_quantity": str(ctx["t1_sold"]),
                    "realized_pnl": f"{realized_pnl:.2f}",
                    "remaining_quantity": str(open_qty),
                    "next_target": str(draft.targets[1]),
                    "can_move_stop_to_entry": can_lock,
                    "default_seconds": 45,
                }

            order_state = await self.engine.plan_order_status(plan["id"])
            status = order_state["status"]
            if status not in {"armed", "partially_filled", "open", "closed", "disconnected_at_broker"}:
                # Include recently canceled/inactive plans in catch-up only, not active trade cards.
                for ev in ctx["events"]:
                    catch_up_events.append({
                        "plan_id": plan["id"], "symbol": symbol, "kind": ev["kind"],
                        "time": ev["payload"].get("at") or ev["payload"].get("executed_at") or ev["payload"].get("submitted_at") or ev["payload"].get("created_at"),
                        "summary": self._event_summary(symbol, ev),
                    })
                continue

            timeline = []
            for ev in reversed(ctx["events"]):
                item = {
                    "event_id": ev["event_id"], "kind": ev["kind"],
                    "time": ev["payload"].get("at") or ev["payload"].get("executed_at") or ev["payload"].get("submitted_at") or ev["payload"].get("created_at"),
                    "summary": self._event_summary(symbol, ev),
                }
                timeline.append(item)
                catch_up_events.append({"plan_id": plan["id"], "symbol": symbol, **item})

            can_stop_to_entry = bool(
                ctx["can_modify_stop"] and avg_entry is not None and current_stop is not None
                and current_stop < avg_entry and (current_px is None or current_px > avg_entry)
            )
            time_exit_leg = next((l for l in ctx["submitted_legs"] if l.get("time_condition")), None)

            orbit_trades.append({
                "plan_id": plan["id"],
                "revision": plan["revision"],
                "symbol": symbol,
                "conid": draft.conid,
                "instrument": draft.instrument,
                "horizon": draft.horizon,
                "playbook": draft.playbook,
                "right": metadata.get("right") if metadata else None,
                "expiry": metadata.get("expiry") if metadata else None,
                "strike": metadata.get("strike") if metadata else None,
                "status": status,
                "planned_quantity": str(planned_qty),
                "filled_quantity": str(bought),
                "unfilled_quantity": str(unfilled_qty),
                "open_quantity": str(open_qty),
                "sold_quantity": str(ctx["sold"]),
                "avg_entry": f"{avg_entry:.2f}" if avg_entry is not None else None,
                "current_price": f"{current_px:.2f}" if current_px is not None else None,
                "market_data_type": mdt,
                "realized_pnl": f"{realized_pnl:.2f}",
                "unrealized_pnl": f"{unrealized_pnl:.2f}" if unrealized_pnl is not None else None,
                "total_pnl": f"{total_pnl:.2f}" if total_pnl is not None else None,
                "current_stop": f"{current_stop:.2f}" if current_stop is not None else None,
                "min_tick": str(metadata.get("min_tick")) if metadata and metadata.get("min_tick") else "0.01",
                "stop_order_ids": [o.order_id for o in ctx["open_stops"]],
                "can_modify_stop": ctx["can_modify_stop"],
                "stop_modify_reason": ctx["stop_modify_reason"],
                "can_tighten": ctx["can_modify_stop"],
                "can_stop_to_entry": can_stop_to_entry,
                "can_widen": bool(ctx["can_modify_stop"] and not lock_reasons),
                "can_exit": bool(connected and open_qty > 0),
                "can_cancel_armed": bool(connected and bool(ctx["open_entries"]) and bought == 0),
                "worst_case": f"{worst_case:.2f}" if worst_case is not None else None,
                "worst_case_note": worst_case_note,
                "planned_risk": str(draft.risk_budget),
                "targets": [
                    {
                        "index": i,
                        "price": str(t),
                        "filled": bool(i == 0 and ctx["t1_sold"] > 0),
                    }
                    for i, t in enumerate(draft.targets)
                ],
                "time_exit": time_exit_leg.get("time_condition") if time_exit_leg else None,
                "partial_fill": partial_fill,
                "target1_fork": target1_fork,
                "events": timeline,
                "open_orders": order_state["open_orders"],
            })

        # Broker holdings & non-Orbit working orders (Scenario 16)
        recon = self.adapter.get_reconciliation() if connected else None
        raw_positions = getattr(recon, "positions", []) if recon else []
        raw_open_orders = getattr(recon, "open_orders", []) if recon else []
        held_long_conids = {p.conid for p in raw_positions if p.position > 0}

        working_orders = []
        protect_stop_by_conid: dict[int, float] = {}
        for o in raw_open_orders:
            if o.order_ref in all_orbit_refs:
                continue
            kind = _classify_working_order(o, held_long_conids)
            if kind == "protect" and o.stop_price is not None:
                protect_stop_by_conid[o.conid] = o.stop_price
            working_orders.append({
                "order_id": o.order_id,
                "conid": o.conid,
                "symbol": o.symbol,
                "side": o.side,
                "quantity": o.quantity,
                "order_type": o.order_type,
                "lmt_price": o.lmt_price,
                "stop_price": o.stop_price,
                "status": o.status,
                "kind": kind,
                "description": _describe_order(o),
                "requires_hold": kind == "protect",
            })

        today_et = now.astimezone(ET).date()
        holdings = []
        unmatched_position_changes = []
        invested_total = Decimal(0)
        day_pnl_total = Decimal(0)
        has_day_pnl = False

        for pos in raw_positions:
            if pos.position == 0:
                continue
            is_orbit = pos.conid in active_orbit_conids
            if is_orbit and Decimal(str(pos.position)) != active_orbit_conids[pos.conid]:
                unmatched_position_changes.append({
                    "conid": pos.conid, "symbol": pos.symbol,
                    "broker_quantity": str(pos.position),
                    "orbit_tracked_quantity": str(active_orbit_conids[pos.conid]),
                    "message": f"{pos.symbol} broker position ({pos.position}) differs from Orbit's log ({active_orbit_conids[pos.conid]}). A fill or change occurred outside Orbit.",
                })
            sec_type = pos.sec_type or "STK"
            is_option = sec_type == "OPT"
            mult = Decimal(str(pos.multiplier or ("100" if is_option else "1")))
            qty = Decimal(str(pos.position))
            avg = Decimal(str(pos.avg_cost)) / mult if (is_option and pos.avg_cost > 0 and mult > 0) else Decimal(str(pos.avg_cost))
            mkt_px = Decimal(str(pos.market_price)) if pos.market_price is not None else None
            mkt_val = Decimal(str(pos.market_value)) if pos.market_value is not None else (
                (mkt_px * qty * mult) if mkt_px is not None else None
            )
            unreal = Decimal(str(pos.unrealized_pnl)) if pos.unrealized_pnl is not None else (
                ((mkt_px - avg) * qty * mult) if mkt_px is not None else None
            )
            cost_basis = avg * qty * mult
            unreal_pct = float((unreal / cost_basis) * 100) if (unreal is not None and cost_basis > 0) else None
            if mkt_val is not None:
                invested_total += mkt_val
            if pos.daily_pnl is not None:
                day_pnl_total += Decimal(str(pos.daily_pnl))
                has_day_pnl = True

            dte = _parse_dte(pos.expiry, today_et) if is_option else None
            stop_px = protect_stop_by_conid.get(pos.conid)
            protection_status = (
                "option_defined_risk" if is_option
                else "protected" if stop_px is not None
                else "no_stop"
            )
            label = (
                f"{pos.symbol} ${pos.strike:g} {'call' if pos.right == 'C' else 'put'}"
                if is_option and pos.strike is not None and pos.right
                else pos.symbol
            )
            vs_spy = await self._vs_spy_3m(pos.conid) if not is_option else None
            holdings.append({
                "conid": pos.conid,
                "symbol": pos.symbol,
                "label": label,
                "sec_type": sec_type,
                "is_option": is_option,
                "is_orbit": is_orbit,
                "quantity": float(pos.position),
                "avg_cost": f"{avg:.2f}",
                "market_price": f"{mkt_px:.2f}" if mkt_px is not None else None,
                "market_value": f"{mkt_val:.2f}" if mkt_val is not None else None,
                "unrealized_pnl": f"{unreal:.2f}" if unreal is not None else None,
                "unrealized_pct": round(unreal_pct, 2) if unreal_pct is not None else None,
                "daily_pnl": f"{Decimal(str(pos.daily_pnl)):.2f}" if pos.daily_pnl is not None else None,
                "vs_spy_3m": vs_spy,
                "expiry": pos.expiry,
                "dte": dte,
                "right": pos.right,
                "strike": pos.strike,
                "multiplier": str(mult),
                "at_risk_value": f"{mkt_val:.2f}" if (is_option and mkt_val is not None) else None,
                "protection_status": protection_status,
                "stop_price": f"{Decimal(str(stop_px)):.2f}" if stop_px is not None else None,
            })

        account_summary = {"cash": None, "buying_power": None, "account_value": None,
                           "invested": f"{invested_total:.2f}" if raw_positions else None,
                           "day_pnl": f"{day_pnl_total:.2f}" if has_day_pnl else None,
                           "freshness": "unknown"}
        if connected:
            try:
                snap = await self.adapter.entry_account_snapshot()
                summary = snap.get("summary", {})
                account_summary["freshness"] = snap.get("summary_freshness", "unknown")
                for src, dst in (("TotalCashValue", "cash"), ("BuyingPower", "buying_power"), ("NetLiquidation", "account_value")):
                    val = summary.get(src, {}).get("value")
                    if val is not None:
                        account_summary[dst] = f"{number(val):.2f}"
            except (IBKRError, RuntimeError, TimeoutError, ValueError):
                pass

        catch_up_events.sort(key=lambda item: item.get("time") or "", reverse=True)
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

    @staticmethod
    def _event_summary(symbol: str, event: dict) -> str:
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
            return f"Canceled unfilled remainder on {symbol}"
        if kind == "guardrail_canceled":
            return f"Armed entry canceled by guardrail ({', '.join(p.get('guardrail_reasons', []))})"
        if kind == "entry_canceled":
            return f"Armed entry canceled on {symbol}"
        return f"{symbol}: {kind}"

    async def tighten_stop(self, plan_id: str, new_stop: Decimal | None = None) -> dict:
        async with _plan_lock(plan_id):
            ctx = await self._trade_context(plan_id)
            if not ctx["can_modify_stop"]:
                raise PlanConflict(ctx["stop_modify_reason"] or "Stop cannot be modified")
            metadata, tick = await self._tick_for(ctx["draft"].conid)
            current_stop = ctx["current_stop"]
            avg_entry = ctx["avg_entry"]
            current_px, _ = await self._live_price(ctx["draft"].conid, metadata)

            if new_stop is None:
                if current_px is not None and avg_entry is not None and current_px - avg_entry >= Decimal("0.30") and current_stop < avg_entry:
                    target_stop = _qtick(avg_entry, tick)
                else:
                    target_stop = _qtick(current_stop + max(tick, Decimal("0.20")), tick)
            else:
                if new_stop % tick:
                    raise ValueError("Stop price must align to the broker tick size")
                target_stop = new_stop

            if target_stop <= current_stop:
                raise PlanConflict("Tightening must raise the stop above its current price")
            if current_px is not None and target_stop >= current_px:
                raise PlanConflict("Too close to current market price to tighten there")

            modified = [
                self.adapter.modify_engine_stop(
                    order.order_id, expected_order_ref=order.order_ref, new_stop=float(target_stop), reducing=True,
                )
                for order in ctx["open_stops"]
            ]
            await self.db.record_engine_event(
                f"tighten:{plan_id}:{uuid4().hex}", plan_id, "stop_tightened",
                {"old_stop": str(current_stop), "new_stop": str(target_stop), "modified": modified,
                 "at": self.engine.now().isoformat()},
            )
            return {"plan_id": plan_id, "old_stop": str(current_stop), "new_stop": str(target_stop), "modified": modified}

    async def stop_to_entry(self, plan_id: str) -> dict:
        async with _plan_lock(plan_id):
            ctx = await self._trade_context(plan_id)
            if not ctx["can_modify_stop"]:
                raise PlanConflict(ctx["stop_modify_reason"] or "Stop cannot be modified")
            if ctx["avg_entry"] is None:
                raise PlanConflict("No filled entry price yet")
            metadata, tick = await self._tick_for(ctx["draft"].conid)
            entry_stop = _qtick(ctx["avg_entry"], tick)
            if ctx["current_stop"] >= entry_stop:
                raise PlanConflict("Stop is already at or above entry")
            current_px, _ = await self._live_price(ctx["draft"].conid, metadata)
            if current_px is not None and current_px <= entry_stop:
                raise PlanConflict("Current price is at or below entry; cannot move stop to entry")

            modified = [
                self.adapter.modify_engine_stop(
                    order.order_id, expected_order_ref=order.order_ref, new_stop=float(entry_stop), reducing=True,
                )
                for order in ctx["open_stops"]
            ]
            await self.db.record_engine_event(
                f"lock:{plan_id}:{uuid4().hex}", plan_id, "stop_to_entry",
                {"old_stop": str(ctx["current_stop"]), "new_stop": str(entry_stop), "modified": modified,
                 "at": self.engine.now().isoformat()},
            )
            return {"plan_id": plan_id, "old_stop": str(ctx["current_stop"]), "new_stop": str(entry_stop), "modified": modified}

    async def widen_preview(self, plan_id: str, new_stop: Decimal) -> dict:
        ctx = await self._trade_context(plan_id)
        if not ctx["can_modify_stop"]:
            raise PlanConflict(ctx["stop_modify_reason"] or "Stop cannot be modified")
        _, tick = await self._tick_for(ctx["draft"].conid)
        if new_stop % tick:
            raise ValueError("Stop price must align to the broker tick size")
        current_stop = ctx["current_stop"]
        if new_stop >= current_stop:
            raise ValueError("Widening must place the stop below its current price")

        policy = await self.engine.settings()
        ledger = await self.engine.reconcile()
        now = self.engine.now()
        avg_entry = ctx["avg_entry"]
        open_qty = ctx["open_qty"]
        realized = ctx["realized_pnl"]

        current_loss = max(Decimal(0), (avg_entry - current_stop) * open_qty - realized)
        new_loss = max(Decimal(0), (avg_entry - new_stop) * open_qty - realized)
        blocks = []
        if getattr(self.adapter, "_kill_switch_active", False):
            blocks.append("kill_switch_active")
        if new_loss > policy.max_risk:
            blocks.append("max_risk")
        if number(ledger["realized_loss_today"]) >= policy.daily_loss_limit:
            blocks.append("daily_loss")
        if ledger["cooldown_until"] and datetime.fromisoformat(ledger["cooldown_until"]) > now:
            blocks.append("cooldown")
        if ledger["incomplete"]:
            blocks.append("unresolved_executions_or_commissions")

        return {
            "plan_id": plan_id,
            "current_stop": str(current_stop),
            "new_stop": str(new_stop),
            "current_risk": f"{current_loss:.2f}",
            "new_risk": f"{new_loss:.2f}",
            "max_risk": str(policy.max_risk),
            "allowed": not blocks,
            "blocks": blocks,
        }

    async def widen_stop(self, plan_id: str, new_stop: Decimal, expected_stop: Decimal, reason: str) -> dict:
        async with _plan_lock(plan_id):
            preview = await self.widen_preview(plan_id, new_stop)
            if not preview["allowed"]:
                raise PlanBlockedError(preview["blocks"], preview)
            # Re-read fresh trade context under the per-plan lock right before modifying IBKR stops.
            ctx = await self._trade_context(plan_id)
            if not ctx["can_modify_stop"]:
                raise PlanConflict(ctx["stop_modify_reason"] or "Stop cannot be modified")
            if ctx["current_stop"] != expected_stop:
                raise PlanConflict("Stop price changed while preparing to widen; review the latest stop first")

            modified = [
                self.adapter.modify_engine_stop(
                    order.order_id, expected_order_ref=order.order_ref, new_stop=float(new_stop), reducing=False,
                )
                for order in ctx["open_stops"]
            ]
            await self.db.record_engine_event(
                f"widen:{plan_id}:{uuid4().hex}", plan_id, "stop_widened",
                {"old_stop": str(ctx["current_stop"]), "new_stop": str(new_stop), "reason": reason,
                 "new_risk": preview["new_risk"], "modified": modified, "at": self.engine.now().isoformat()},
            )
            return {**preview, "reason": reason, "modified": modified}

    async def exit_trade(self, plan_id: str) -> dict:
        async with _plan_lock(plan_id):
            ctx = await self._trade_context(plan_id)
            if not ctx["connected"]:
                raise IBKRConnectionError("Gateway is disconnected. Orbit cannot submit an exit until it reconnects.")
            if ctx["open_qty"] <= 0:
                raise PlanConflict("No open position to exit for this plan")
            # Prevent duplicate market exits from double-clicks or concurrent retries before fill arrives.
            if any(
                e["kind"] == "trade_exited" and e["payload"].get("open_qty_at_exit") == str(ctx["open_qty"])
                and e["payload"].get("sold_at_exit") == str(ctx["sold"])
                for e in ctx["events"]
            ):
                raise PlanConflict("A market exit for this open quantity was already submitted; wait for broker reconciliation")
            metadata = await self.adapter.contract_metadata(ctx["draft"].conid)
            cancel_ids = [o.order_id for o in ctx["open_orders"]]
            order_ref = f"ORBIT:P2:{plan_id}:{ctx['plan']['revision']}:exit"
            result = await self.adapter.exit_engine_position(
                conid=ctx["draft"].conid,
                metadata=metadata,
                quantity=float(ctx["open_qty"]),
                order_ref=order_ref,
                cancel_order_ids=cancel_ids,
            )
            await self.db.record_engine_event(
                f"exit:{plan_id}:{uuid4().hex}", plan_id, "trade_exited",
                {"quantity": str(ctx["open_qty"]), "open_qty_at_exit": str(ctx["open_qty"]),
                 "sold_at_exit": str(ctx["sold"]), "result": result, "at": self.engine.now().isoformat()},
            )
            return {"plan_id": plan_id, "quantity": str(ctx["open_qty"]), "result": result}

    async def cancel_remainder(self, plan_id: str) -> dict:
        async with _plan_lock(plan_id):
            ctx = await self._trade_context(plan_id)
            if not ctx["connected"]:
                raise IBKRConnectionError("Gateway is disconnected. Remaining entry orders stay at IBKR until reconnect.")
            if not ctx["open_entries"]:
                raise PlanConflict("No unfilled entry remainder to cancel")
            self.adapter.assert_paper_identity()
            canceled = [
                self.adapter.cancel_engine_order(order.order_id, expected_order_ref=order.order_ref)
                for order in ctx["open_entries"]
            ]
            await self.db.record_engine_event(
                f"remainder:{plan_id}:{uuid4().hex}", plan_id, "remainder_canceled",
                {"canceled": canceled, "at": self.engine.now().isoformat()},
            )
            return {"plan_id": plan_id, "canceled": canceled}

    async def resolve_fork(self, plan_id: str, choice: str, *, auto_expired: bool = False) -> dict:
        ctx = await self._trade_context(plan_id)
        if any(e["kind"] == "fork_resolved" for e in ctx["events"]):
            raise PlanConflict("Target 1 decision was already applied for this trade")
        action_result = None
        if choice == "stop_to_entry":
            action_result = await self.stop_to_entry(plan_id)
        elif choice == "exit":
            action_result = await self.exit_trade(plan_id)
        await self.db.record_engine_event(
            f"fork:{plan_id}:{uuid4().hex}", plan_id, "fork_resolved",
            {"choice": choice, "auto_expired": auto_expired, "at": self.engine.now().isoformat()},
        )
        return {"plan_id": plan_id, "choice": choice, "auto_expired": auto_expired, "result": action_result}

    async def flatten_orbit(self) -> dict:
        """D45: Close Orbit-managed trades and cancel Orbit-armed entries ONLY. Never touch other holdings."""
        if not self._connected():
            raise IBKRConnectionError("Gateway is disconnected. Orbit cannot flatten resting broker orders until reconnect.")
        self.adapter.assert_paper_identity()
        snapshot = await self.live_snapshot()
        canceled_armed = []
        exited_trades = []
        for trade in snapshot["orbit_trades"]:
            pid = trade["plan_id"]
            if trade["can_cancel_armed"]:
                canceled_armed.append(await self.engine.cancel_armed_entry(pid, reason="flatten_orbit"))
            elif trade["can_exit"]:
                exited_trades.append(await self.exit_trade(pid))
        other_holdings = [h for h in snapshot["holdings"] if not h["is_orbit"]]
        return {
            "scope": "orbit_only",
            "canceled_armed": canceled_armed,
            "exited_trades": exited_trades,
            "untouched_holdings_count": len(other_holdings),
            "untouched_working_orders_count": len(snapshot["working_orders"]),
        }

    async def close_holding(self, conid: int) -> dict:
        if not self._connected():
            raise IBKRConnectionError("Gateway is disconnected. Reconnect before closing a holding.")
        self.adapter.assert_paper_identity()
        snapshot = await self.live_snapshot()
        holding = next((h for h in snapshot["holdings"] if h["conid"] == conid), None)
        if holding is None:
            raise KeyError("Holding not found")
        if holding["is_orbit"]:
            raise PlanConflict("This position belongs to an Orbit trade; use Orbit exit instead")
        metadata = await self.adapter.contract_metadata(conid)
        cancel_ids = [o["order_id"] for o in snapshot["working_orders"] if o["conid"] == conid]
        result = await self.adapter.exit_engine_position(
            conid=conid, metadata=metadata, quantity=abs(holding["quantity"]),
            order_ref=f"ORBIT:HOLD:{conid}:close", cancel_order_ids=cancel_ids,
        )
        return {"conid": conid, "symbol": holding["symbol"], "result": result}

    async def protect_holding(self, conid: int, stop_price: Decimal) -> dict:
        if not self._connected():
            raise IBKRConnectionError("Gateway is disconnected. Reconnect before placing a protective stop.")
        self.adapter.assert_paper_identity()
        snapshot = await self.live_snapshot()
        holding = next((h for h in snapshot["holdings"] if h["conid"] == conid), None)
        if holding is None:
            raise KeyError("Holding not found")
        if holding["is_option"]:
            raise ValueError("Options have defined premium risk; automatic option stops are not supported")
        if holding["is_orbit"]:
            raise PlanConflict("Manage Orbit trade stops through the live trade controls")
        metadata, tick = await self._tick_for(conid)
        if stop_price % tick:
            raise ValueError("Stop price must align to the broker tick size")
        current_px, _ = await self._live_price(conid, metadata)
        if current_px is not None and stop_price >= current_px:
            raise ValueError("Protective stop must be below the current market price")
        result = self.adapter.protect_holding_stop(
            conid=conid, metadata=metadata, quantity=abs(holding["quantity"]), stop_price=float(stop_price),
        )
        return {"conid": conid, "symbol": holding["symbol"], "stop_price": str(stop_price), "result": result}

    async def cancel_working_order(self, order_id: int, *, confirmed_hold: bool = False) -> dict:
        if not self._connected():
            raise IBKRConnectionError("Gateway is disconnected. Working orders remain at IBKR until reconnect.")
        self.adapter.assert_paper_identity()
        snapshot = await self.live_snapshot()
        order = next((o for o in snapshot["working_orders"] if o["order_id"] == order_id), None)
        if order is None:
            raise KeyError("Working order not found")
        is_protect = order["kind"] == "protect"
        if is_protect and not confirmed_hold:
            raise PlanConflict("Removing a protective stop adds risk and requires a 400 ms human hold")
        result = self.adapter.cancel_working_order(order_id, reducing=not is_protect)
        return {"order_id": order_id, "kind": order["kind"], "result": result}

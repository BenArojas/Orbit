"""Phase 6 Live trade management, stop edits, forks, catch-up, holdings, and Orbit-only Flatten all."""
from __future__ import annotations

import asyncio
from datetime import datetime
from decimal import Decimal
from uuid import uuid4

from domain.option_exit import exit_block
from domain.option_management import TERMINAL_OPTION_EXIT, is_managed_option_ref
from domain.option_positions import reconcile_option
from exceptions import IBKRConnectionError
from models.live_options import OptionExitScope, SkippedExit
from services.live_market_reads import live_price, tick_for, vs_spy_3m
from services.live_options import load_exit_scope
from services.live_order_roles import qtick
from services.live_snapshot import build_live_snapshot
from services.live_trade_context import build_trade_context
from services.plan_engine import PlanEngine
from services.plan_errors import PlanBlockedError
from services.plan_store import PlanConflict
from services.plan_values import number
from services.tws_account_scope import verify_trading_identity

_PLAN_LOCKS: dict[str, asyncio.Lock] = {}


def _plan_lock(plan_id: str) -> asyncio.Lock:
    lock = _PLAN_LOCKS.get(plan_id)
    if lock is None:
        lock = asyncio.Lock()
        _PLAN_LOCKS[plan_id] = lock
    return lock


def _widen_blocks(adapter, new_loss, policy, ledger, now):
    blocks = []
    if getattr(adapter, "_kill_switch_active", False):
        blocks.append("kill_switch_active")
    if new_loss > policy.max_risk:
        blocks.append("max_risk")
    if number(ledger["realized_loss_today"]) >= policy.daily_loss_limit:
        blocks.append("daily_loss")
    if ledger["cooldown_until"] and datetime.fromisoformat(ledger["cooldown_until"]) > now:
        blocks.append("cooldown")
    if ledger["incomplete"]:
        blocks.append("unresolved_executions_or_commissions")
    return blocks


def _check_exit_account(adapter, account: str | None) -> None:
    if account is None or verify_trading_identity(adapter) != account:
        raise PlanConflict("The verified broker account changed while checking the exit.")


def _check_scope_account(adapter, scope: OptionExitScope, account: str) -> None:
    if scope.account != account:
        raise PlanConflict("The verified broker account changed while checking the exit.")
    _check_exit_account(adapter, account)


def _check_trade_option(scope, draft, plan_id, open_qty, metadata):
    if draft.instrument != "option":
        return
    evidence = scope.position_evidence.get(plan_id)
    if evidence is None or scope.option_quantities.get(plan_id) != open_qty:
        raise PlanConflict("The option's registered fills changed while checking its exit.")
    evidence.contracts[draft.conid] = metadata
    position = reconcile_option(evidence)
    if position.state != "open":
        raise PlanConflict(position.attention_reason or "The option position could not be verified.")


def _resolve_tighten_target(draft, current_stop, avg_entry, current_px, tick, new_stop: Decimal | None) -> Decimal:
    is_short = draft.direction == "short"
    if new_stop is None:
        step = max(tick, Decimal("0.20"))
        if is_short:
            jump = current_px is not None and avg_entry is not None and avg_entry - current_px >= Decimal("0.30") and current_stop > avg_entry
            target_stop = qtick(avg_entry, tick) if jump else qtick(current_stop - step, tick)
        else:
            jump = current_px is not None and avg_entry is not None and current_px - avg_entry >= Decimal("0.30") and current_stop < avg_entry
            target_stop = qtick(avg_entry, tick) if jump else qtick(current_stop + step, tick)
    else:
        if new_stop % tick:
            raise ValueError("Stop price must align to the broker tick size")
        target_stop = new_stop
    if target_stop <= 0:
        raise PlanConflict("Stop price must remain positive")
    if is_short:
        if target_stop >= current_stop:
            raise PlanConflict("Tightening must lower the stop below its current price")
        if current_px is not None and target_stop <= current_px:
            raise PlanConflict("Too close to current market price to tighten there")
    else:
        if target_stop <= current_stop:
            raise PlanConflict("Tightening must raise the stop above its current price")
        if current_px is not None and target_stop >= current_px:
            raise PlanConflict("Too close to current market price to tighten there")
    return target_stop


class LiveTradeService:
    def __init__(self, db, adapter, engine: PlanEngine, data=None) -> None:
        self.db = db
        self.adapter = adapter
        self.engine = engine
        self.data = data

    def _connected(self) -> bool:
        return self.engine._adapter_connected()

    async def _tick_for(self, conid: int) -> tuple[dict, Decimal]:
        return await tick_for(self.adapter, conid)

    async def _trade_context(self, plan_id: str) -> dict:
        return await build_trade_context(self.engine, self.db, self.adapter, plan_id, self._connected)

    async def _live_price(self, conid: int, metadata: dict | None = None) -> tuple[Decimal | None, str]:
        return await live_price(self.adapter, self._connected, conid, metadata)

    async def _vs_spy_3m(self, conid: int) -> float | None:
        return await vs_spy_3m(self.engine, self.data, self._connected, conid)

    async def live_snapshot(self) -> dict:
        return await build_live_snapshot(self.engine, self.db, self.adapter, self.data, self._connected)

    async def _guard_managed_option_exit(self, plan_id: str) -> None:
        records = await self.db.option_exit_records(plan_id)
        if any(record["status"] not in TERMINAL_OPTION_EXIT for record in records):
            raise PlanConflict("A managed option exit is pending. Check its ticket before another exit.")

    def _guard_managed_option_cancel(self, order_id: int) -> None:
        if any(order.order_id == order_id and is_managed_option_ref(order.order_ref)
               for order in getattr(self.adapter.get_reconciliation(), "open_orders", ())):
            raise PlanConflict("Cancel this order from its managed option exit ticket.")

    async def tighten_stop(self, plan_id: str, new_stop: Decimal | None = None) -> dict:
        async with _plan_lock(plan_id):
            ctx = await self._trade_context(plan_id)
            if not ctx["can_modify_stop"]:
                raise PlanConflict(ctx["stop_modify_reason"] or "Stop cannot be modified")
            metadata, tick = await self._tick_for(ctx["draft"].conid)
            current_stop = ctx["current_stop"]
            current_px, _ = await self._live_price(ctx["draft"].conid, metadata)
            target_stop = _resolve_tighten_target(
                ctx["draft"], current_stop, ctx["avg_entry"], current_px, tick, new_stop,
            )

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
            is_short = ctx["draft"].direction == "short"
            metadata, tick = await self._tick_for(ctx["draft"].conid)
            entry_stop = qtick(ctx["avg_entry"], tick)
            if is_short and ctx["current_stop"] <= entry_stop:
                raise PlanConflict("Stop is already at or below entry")
            if not is_short and ctx["current_stop"] >= entry_stop:
                raise PlanConflict("Stop is already at or above entry")
            current_px, _ = await self._live_price(ctx["draft"].conid, metadata)
            if current_px is not None and is_short and current_px >= entry_stop:
                raise PlanConflict("Current price is at or above entry; cannot move stop to entry")
            if current_px is not None and not is_short and current_px <= entry_stop:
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
        is_short = ctx["draft"].direction == "short"
        current_stop = ctx["current_stop"]
        if is_short and new_stop <= current_stop:
            raise ValueError("Widening must place the stop above its current price")
        if not is_short and new_stop >= current_stop:
            raise ValueError("Widening must place the stop below its current price")

        policy = await self.engine.settings()
        ledger = await self.engine.reconcile()
        now = self.engine.now()
        avg_entry = ctx["avg_entry"]
        open_qty = ctx["open_qty"]
        realized = ctx["realized_pnl"]

        cur_unit = (current_stop - avg_entry) if is_short else (avg_entry - current_stop)
        new_unit = (new_stop - avg_entry) if is_short else (avg_entry - new_stop)
        current_loss = max(Decimal(0), cur_unit * open_qty - realized)
        new_loss = max(Decimal(0), new_unit * open_qty - realized)
        blocks = _widen_blocks(self.adapter, new_loss, policy, ledger, now)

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
        return await self._exit_trade(plan_id)

    async def _exit_trade(self, plan_id: str, *, account: str | None = None) -> dict:
        async with _plan_lock(plan_id):
            if not self._connected():
                raise IBKRConnectionError("Gateway is disconnected. Orbit cannot submit an exit until it reconnects.")
            account = account or verify_trading_identity(self.adapter)
            ctx = await self._trade_context(plan_id)
            draft = ctx["draft"]
            if draft.instrument in {"option", "option_spread"}:
                await self._guard_managed_option_exit(plan_id)
            metadata = (
                await self.adapter.contract_metadata(draft.conid)
                if draft.instrument != "option_spread" and ctx["open_qty"] > 0 else None
            )
            scope = await load_exit_scope(self.engine)
            _check_scope_account(self.adapter, scope, account)
            blocked = exit_block(scope, draft.conid, plan_id)
            if blocked or (metadata and metadata.get("secType") == "BAG"):
                raise PlanConflict(blocked or "Close both spread legs together at IBKR.")
            if ctx["open_qty"] <= 0:
                raise PlanConflict("No open position to exit for this plan")
            _check_trade_option(scope, draft, plan_id, ctx["open_qty"], metadata)
            # Prevent duplicate market exits from double-clicks or concurrent retries before fill arrives.
            if any(
                e["kind"] == "trade_exited" and e["payload"].get("open_qty_at_exit") == str(ctx["open_qty"])
                and e["payload"].get("sold_at_exit") == str(ctx["sold"])
                for e in ctx["events"]
            ):
                raise PlanConflict("A market exit for this open quantity was already submitted; wait for broker reconciliation")
            return await self._submit_exit(ctx, metadata, scope)

    async def _submit_exit(self, ctx, metadata, scope: OptionExitScope) -> dict:
        plan_id = ctx["plan"]["id"]
        _check_exit_account(self.adapter, scope.account)
        cancel_ids = scope.plan_working_orders.get(plan_id, [])
        prior_exits = sum(1 for ref in ctx["all_refs"] if ":exit" in ref)
        suffix = "exit" if prior_exits == 0 else f"exit{prior_exits + 1}"
        order_ref = f"ORBIT:P2:{plan_id}:{ctx['plan']['revision']}:{suffix}"
        exit_action = "BUY" if ctx["draft"].direction == "short" else "SELL"
        await self.db.register_engine_exit_order(plan_id, ctx["plan"]["revision"], {
            "order_ref": order_ref, "role": "exit", "conid": ctx["draft"].conid,
            "action": exit_action, "quantity": int(ctx["open_qty"]), "order_type": "MKT",
        })
        _check_exit_account(self.adapter, scope.account)
        result = await self.adapter.exit_engine_position(
            conid=ctx["draft"].conid,
            metadata=metadata,
            quantity=float(ctx["open_qty"]),
            order_ref=order_ref,
            cancel_order_ids=cancel_ids,
            action=exit_action,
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
            if ctx["draft"].instrument in {"option", "option_spread"}:
                await self._guard_managed_option_exit(plan_id)
            if not ctx["open_entries"]:
                raise PlanConflict("No unfilled entry remainder to cancel")
            verify_trading_identity(self.adapter)
            canceled = [
                self.adapter.cancel_engine_order(order.order_id, expected_order_ref=order.order_ref)
                for order in ctx["open_entries"]
            ]
            protection = await self._verify_post_cancel_protection(plan_id)
            await self.db.record_engine_event(
                f"remainder:{plan_id}:{uuid4().hex}", plan_id, "remainder_canceled",
                {"canceled": canceled, **protection, "at": self.engine.now().isoformat()},
            )
            return {"plan_id": plan_id, "canceled": canceled, **protection}

    async def _verify_post_cancel_protection(self, plan_id: str) -> dict:
        refresh = getattr(self.adapter, "refresh_open_orders", None)
        if callable(refresh):
            try:
                await refresh()
            except Exception:
                pass
        post = await self._trade_context(plan_id)
        open_qty = post["open_qty"]
        protected_qty = sum((Decimal(str(o.quantity)) for o in post["open_stops"]), Decimal(0))
        if post["draft"].instrument == "option" or open_qty <= 0 or protected_qty == open_qty:
            status = "verified"
        elif protected_qty <= 0:
            status = "unprotected"
        else:
            status = "mismatch"
        return {"protection_status": status, "open_quantity": str(open_qty), "protected_quantity": str(protected_qty)}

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
        account = verify_trading_identity(self.adapter)
        snapshot = await self.live_snapshot()
        scope = await load_exit_scope(self.engine)
        _check_scope_account(self.adapter, scope, account)
        canceled_armed = []
        exited_trades = []
        skipped: dict[str, SkippedExit] = dict(scope.occupied_spreads)
        for trade in snapshot["orbit_trades"]:
            pid = trade["plan_id"]
            try:
                if trade["instrument"] in {"option", "option_spread"}:
                    await self._guard_managed_option_exit(pid)
                if pid in scope.unfilled_spreads:
                    canceled_armed.append(await self._cancel_unfilled_spread(pid, account))
                elif pid in scope.spread_plans:
                    continue
                elif trade["can_cancel_armed"]:
                    _check_exit_account(self.adapter, account)
                    blocked = exit_block(scope, trade["conid"], pid)
                    if blocked:
                        raise PlanConflict(blocked)
                    canceled_armed.append(await self.engine.cancel_armed_entry(pid, reason="flatten_orbit"))
                elif trade["can_exit"] or trade["status"] == "check_positions" or number(trade["open_quantity"]) > 0:
                    exited_trades.append(await self._exit_trade(pid, account=account))
            except PlanConflict as exc:
                skipped[pid] = {"plan_id": pid, "symbol": trade["symbol"], "reason": str(exc)}
        other_holdings = [h for h in snapshot["holdings"] if not h["is_orbit"]]
        return {
            "scope": "orbit_only",
            "canceled_armed": canceled_armed,
            "exited_trades": exited_trades,
            "skipped_exits": list(skipped.values()),
            "untouched_holdings_count": len(other_holdings),
            "untouched_working_orders_count": len(snapshot["working_orders"]),
        }

    async def _cancel_unfilled_spread(self, plan_id: str, account: str) -> dict:
        async with _plan_lock(plan_id):
            refresh = getattr(self.adapter, "refresh_open_orders", None)
            if callable(refresh):
                await refresh()
            scope = await load_exit_scope(self.engine)
            _check_scope_account(self.adapter, scope, account)
            orders = scope.unfilled_spreads.get(plan_id)
            if not orders:
                reason = scope.occupied_spreads.get(plan_id, {}).get("reason")
                raise PlanConflict(reason or "The spread is no longer a verified unfilled entry.")
            canceled = [self.adapter.cancel_engine_order(oid, expected_order_ref=ref) for oid, ref in orders]
            await self.db.record_engine_event(
                f"entry_canceled:{plan_id}:{uuid4().hex}", plan_id, "entry_canceled",
                {"reason": "flatten_orbit", "guardrail_reasons": [],
                 "canceled": canceled, "at": self.engine.now().isoformat()},
            )
            return {"plan_id": plan_id, "canceled": canceled, "order_state": await self.engine.plan_order_status(plan_id)}

    async def close_holding(self, conid: int) -> dict:
        if not self._connected():
            raise IBKRConnectionError("Gateway is disconnected. Reconnect before closing a holding.")
        account = verify_trading_identity(self.adapter)
        snapshot = await self.live_snapshot()
        holding = next((h for h in snapshot["holdings"] if h["conid"] == conid), None)
        metadata = await self.adapter.contract_metadata(conid) if holding is not None else None
        scope = await load_exit_scope(self.engine)
        _check_scope_account(self.adapter, scope, account)
        if metadata and metadata.get("secType") in {"OPT", "FOP", "BAG"}:
            scope.option_contracts.add(conid)
        blocked = exit_block(scope, conid, None)
        if blocked or (metadata and metadata.get("secType") == "BAG"):
            raise PlanConflict(blocked or "Close both spread legs together at IBKR.")
        quantity = scope.signed_positions.get(conid)
        if holding is None or quantity is None:
            raise KeyError("Holding not found")
        if holding["is_orbit"]:
            raise PlanConflict("This position belongs to an Orbit trade; use Orbit exit instead")
        if quantity < 0:
            raise PlanConflict("Manage short holdings at IBKR")
        cancel_ids = scope.external_working_orders.get(conid, [])
        result = await self.adapter.exit_engine_position(
            conid=conid, metadata=metadata, quantity=float(quantity),
            order_ref=f"ORBIT:HOLD:{conid}:close", cancel_order_ids=cancel_ids,
        )
        return {"conid": conid, "symbol": holding["symbol"], "result": result}

    async def trim_holding(self, conid: int, fraction: str) -> dict:
        if not self._connected():
            raise IBKRConnectionError("Gateway is disconnected. Reconnect before trimming a holding.")
        account = verify_trading_identity(self.adapter)
        snapshot = await self.live_snapshot()
        holding = next((h for h in snapshot["holdings"] if h["conid"] == conid), None)
        metadata = await self.adapter.contract_metadata(conid) if holding is not None else None
        scope = await load_exit_scope(self.engine)
        _check_scope_account(self.adapter, scope, account)
        if metadata and metadata.get("secType") in {"OPT", "FOP", "BAG"}:
            raise PlanConflict("Partial trim is supported for stock holdings only")
        blocked = exit_block(scope, conid, None)
        if blocked:
            raise PlanConflict(blocked)
        quantity = scope.signed_positions.get(conid)
        if holding is None or quantity is None:
            raise KeyError("Holding not found")
        if holding["is_orbit"]:
            raise PlanConflict("This position belongs to an Orbit trade; use Orbit partial trim instead")
        if quantity < 2:
            raise PlanConflict("Need at least 2 open shares to perform a partial trim")
        open_qty = int(quantity)
        trim_qty = min(open_qty - 1, max(1, int(Decimal(open_qty) * Decimal(fraction))))
        cancel_ids = scope.external_working_orders.get(conid, [])
        result = await self.adapter.exit_engine_position(
            conid=conid, metadata=metadata, quantity=float(trim_qty),
            order_ref=f"ORBIT:HOLD:{conid}:trim", cancel_order_ids=cancel_ids,
        )
        return {
            "conid": conid, "symbol": holding["symbol"],
            "trimmed_quantity": str(trim_qty), "surviving_quantity": str(open_qty - trim_qty),
            "result": result,
        }

    async def protect_holding(self, conid: int, stop_price: Decimal) -> dict:
        if not self._connected():
            raise IBKRConnectionError("Gateway is disconnected. Reconnect before placing a protective stop.")
        verify_trading_identity(self.adapter)
        snapshot = await self.live_snapshot()
        holding = next((h for h in snapshot["holdings"] if h["conid"] == conid), None)
        if holding is None:
            raise KeyError("Holding not found")
        if holding["quantity"] < 0:
            raise PlanConflict("Manage short holdings at IBKR")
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
        account = verify_trading_identity(self.adapter)
        self._guard_managed_option_cancel(order_id)
        snapshot = await self.live_snapshot()
        if verify_trading_identity(self.adapter) != account:
            raise PlanConflict("Broker account changed while checking the working order")
        self._guard_managed_option_cancel(order_id)
        order = next((o for o in snapshot["working_orders"] if o["order_id"] == order_id), None)
        if order is None:
            raise KeyError("Working order not found")
        is_protect = order["kind"] == "protect"
        if is_protect and not confirmed_hold:
            raise PlanConflict("Removing a protective stop adds risk and requires a 400 ms human hold")
        if str(order["status"]).casefold() == "pendingcancel":
            result = {"order_id": order_id, "status": order["status"]}
        else:
            result = self.adapter.cancel_working_order(order_id, reducing=not is_protect)
        return {"order_id": order_id, "kind": order["kind"], "result": result}

    async def working_order_cancellation_status(self, order_id: int) -> dict:
        if not self._connected():
            return {"order_id": order_id, "status": None}
        verify_trading_identity(self.adapter)
        return {"order_id": order_id, "status": self.adapter.working_order_status(order_id)}

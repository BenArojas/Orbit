"""Explicit owner-approved paper order experiment; not an app or agent tool.

Uses SPY, normally one share (101 for the parent-partial experiment),
and refuses an existing SPY position
or order. Writes sanitized evidence continuously; never opens a user database.
"""
from __future__ import annotations

import argparse
import asyncio
import copy
import json
import logging
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from ib_async import Order, Stock, TimeCondition
from services.tws_broker_adapter import TwsBrokerAdapter

ET = ZoneInfo("America/New_York")
TERMINAL = {"Filled", "Cancelled", "ApiCancelled", "Inactive"}


class PaperSpike:
    def __init__(self, output: Path, symbol: str = "SPY"):
        self.adapter = TwsBrokerAdapter()
        self.ib = self.adapter._ib  # Diagnostic only; no product transport added.
        self.symbol = symbol.upper()
        self.prefix = "O2-" + uuid4().hex[:10]
        self.output = output
        self.output.parent.mkdir(parents=True, exist_ok=True)
        self.changed = asyncio.Event()
        self.trades = []
        self.contract = None
        self.exit_at = None
        self.max_shares = 3
        self.last_ask_size = None
        self.errors = []
        self.owns_symbol = False
        self.acknowledged = {}
        self.ib.orderStatusEvent += self.event
        self.ib.openOrderEvent += self.open_order
        self.ib.execDetailsEvent += lambda trade, fill: self.event(trade)
        self.ib.errorEvent += self.error

    def record(self, kind, **values):
        row = {"time": datetime.now(timezone.utc).isoformat(), "run": self.prefix, "kind": kind, **values}
        with self.output.open("a") as f:
            f.write(json.dumps(row, allow_nan=False) + "\n")
        if kind in {"check", "failure", "identity", "cleanup"}:
            print(json.dumps(row), flush=True)
        if kind == "check" and values.get("status") == "fail":
            raise RuntimeError(f"Failed paper check: {values.get('name')}")

    def event(self, trade):
        if trade.order.orderRef.startswith(self.prefix):
            order = trade.order
            self.record("order", ref=order.orderRef, order_id=order.orderId, parent_id=order.parentId,
                        status=trade.orderStatus.status, filled=trade.orderStatus.filled,
                        remaining=trade.orderStatus.remaining, quantity=order.totalQuantity,
                        order_type=order.orderType, tif=order.tif, limit=order.lmtPrice,
                        stop=order.auxPrice, oca=order.ocaGroup, oca_type=order.ocaType)
        self.changed.set()

    def open_order(self, trade):
        oid = trade.order.orderId
        self.acknowledged[oid] = self.acknowledged.get(oid, 0) + 1
        self.event(trade)

    def refresh(self, *trades):
        current = {t.order.orderRef: t for t in self.ib.trades()}
        self.trades = [current.get(t.order.orderRef, t) for t in self.trades]
        return tuple(current.get(t.order.orderRef, t) for t in trades)

    def error(self, req_id, code, message, contract=None):
        if any(t.order.orderId == req_id for t in self.trades):
            self.errors.append((req_id, code))
            self.record("broker_error", order_id=req_id, code=code)
        self.changed.set()

    async def wait(self, predicate, label, timeout=20):
        async def poll():
            while True:
                self.changed.clear()
                if predicate():
                    return
                await self.changed.wait()
        try:
            await asyncio.wait_for(poll(), timeout)
        except TimeoutError:
            raise RuntimeError(f"Timed out: {label}") from None

    def position(self):
        return sum(p.position for p in self.ib.positions() if p.contract.conId == self.contract.conId)

    def price(self, value):
        tick = Decimal(str(self.detail.minTick))
        return float((Decimal(str(value)) / tick).quantize(Decimal(1), rounding=ROUND_HALF_UP) * tick)

    def send(self, order, role):
        account = self.adapter.assert_paper_identity()
        if order.action == "BUY":
            now = datetime.now(ET)
            if not self.market_open <= now < self.market_close - timedelta(minutes=5):
                raise RuntimeError("Outside safe regular-hours experiment window")
            if self.position() + sum(t.orderStatus.remaining for t in self.trades
                                    if t.order.action == "BUY" and not t.isDone()) + order.totalQuantity > self.max_shares:
                raise RuntimeError("Experiment share cap exceeded")
        if not 0 < order.totalQuantity <= self.max_shares or int(order.totalQuantity) != order.totalQuantity or order.action not in {"BUY", "SELL"}:
            raise RuntimeError("Experiment quantity is outside its whole-share cap")
        order.account = account
        order.outsideRth = False
        order.orderRef = f"{self.prefix}:{role}"
        self.record("intent", ref=order.orderRef, action=order.action, quantity=order.totalQuantity,
                    order_type=order.orderType, tif=order.tif, parent_id=order.parentId,
                    limit=order.lmtPrice, stop=order.auxPrice, transmit=order.transmit)
        trade = self.ib.placeOrder(self.contract, order)
        self.trades.append(trade)
        return trade

    async def quote(self):
        self.ib.reqMarketDataType(1)
        ticker = self.ib.reqMktData(self.contract)
        try:
            await self.wait(lambda: ticker.hasBidAsk() and ticker.marketDataType == 1,
                            "live bid/ask")
            if ticker.ask - ticker.bid > .25:
                raise RuntimeError("Spread exceeds experiment limit")
            ask_size = getattr(ticker, "askSize", None)
            self.last_ask_size = int(ask_size) if ask_size is not None and ask_size == ask_size and ask_size > 0 else None
            return Decimal(str(ticker.bid)), Decimal(str(ticker.ask))
        finally:
            self.ib.cancelMktData(self.contract)

    async def connect(self):
        await self.adapter.connect("127.0.0.1", 4002, 1)
        self.adapter.assert_paper_identity()
        self.record("identity", **self.adapter.paper_identity_evidence())

    async def prepare(self):
        await self.connect()
        details = await self.ib.reqContractDetailsAsync(Stock(self.symbol, "SMART", "USD"))
        if len(details) != 1:
            raise RuntimeError("Ambiguous contract")
        self.detail, self.contract = details[0], details[0].contract
        day = datetime.now(ET).strftime("%Y%m%d")
        hours = next((h for h in self.detail.liquidHours.split(";") if h.startswith(day + ":")), "")
        if "CLOSED" in hours or "-" not in hours:
            raise RuntimeError("No broker-verified regular session today")
        start, end = hours.split("-")
        self.market_open = datetime.strptime(start, "%Y%m%d:%H%M").replace(tzinfo=ET)
        self.market_close = datetime.strptime(end, "%Y%m%d:%H%M").replace(tzinfo=ET)
        if self.position() or any(t.contract.conId == self.contract.conId for t in self.ib.openTrades()):
            raise RuntimeError(f"Existing {self.symbol} holding/order: refusing to mix ownership")
        self.owns_symbol = True
        self.ib.pendingTickersEvent += lambda _: self.changed.set()
        self.ib.positionEvent += lambda _: self.changed.set()

    async def bracket(self, name, *, fill=False, passive_ask=False, gtd=False, timed=False, quantity=1):
        bid, ask = await self.quote()
        trigger = bid - Decimal('0.50') if passive_ask else (bid - Decimal('1') if fill else ask + Decimal('10'))
        limit = ask if passive_ask else (ask + Decimal('1') if fill else trigger + Decimal('.10'))
        stop, target = bid - Decimal('2'), ask + Decimal('3')
        parent_id = self.ib.client.getReqId()
        parent = Order(orderId=parent_id, action="BUY", orderType="STP LMT", totalQuantity=quantity,
                       auxPrice=self.price(trigger), lmtPrice=self.price(limit), tif="GTD" if gtd else "DAY", transmit=False)
        if gtd:
            parent.goodTillDate = (datetime.now(ET) + timedelta(seconds=45)).strftime("%Y%m%d %H:%M:%S US/Eastern")
        group = ""  # Let IBKR link siblings by parentId; explicit OCA edits were rejected.
        entry = self.send(parent, name + ":entry")
        profit = self.send(Order(action="SELL", orderType="LMT", totalQuantity=quantity, lmtPrice=self.price(target),
                                 tif="GTC", parentId=parent_id, ocaGroup=group, ocaType=0, transmit=False), name + ":target")
        protective = self.send(Order(action="SELL", orderType="STP", totalQuantity=quantity, auxPrice=self.price(stop),
                                     tif="GTC", parentId=parent_id, ocaGroup=group, ocaType=0, transmit=not timed), name + ":stop")
        timer = None
        if timed:
            at = (self.exit_at or (datetime.now(ET) + timedelta(seconds=20))).strftime("%Y%m%d %H:%M:%S US/Eastern")
            timer = self.send(Order(action="SELL", orderType="MKT", totalQuantity=quantity, tif="GTC", parentId=parent_id,
                                   ocaGroup=group, ocaType=0, conditions=[TimeCondition(isMore=True, time=at)], transmit=True), name + ":time")
        await self.wait(lambda: entry.orderStatus.status in {"PreSubmitted", "Submitted", "Filled", "Inactive"}, name)
        if entry.orderStatus.status == "Inactive":
            raise RuntimeError("Entry rejected")
        self.record("check", name=name + "_accepted", status="pass")
        return entry, profit, protective, timer

    async def cancel(self, trade):
        self.adapter.assert_paper_identity()
        if not trade.order.orderRef.startswith(self.prefix):
            raise RuntimeError("Not owned")
        if not trade.isDone():
            self.ib.cancelOrder(trade.order)
            await self.wait(trade.isDone, "cancel acknowledgment")

    async def modify(self, trade, field, value, name, *, omit_oca=False):
        self.adapter.assert_paper_identity()
        await self.ib.reqOpenOrdersAsync()
        before = self.acknowledged.get(trade.order.orderId, 0)
        error_start = len(self.errors)
        order = copy.deepcopy(trade.order)
        setattr(order, field, self.price(value))
        original_oca = (order.ocaGroup, order.ocaType)
        if omit_oca:
            order.ocaGroup, order.ocaType = "", 0
        self.ib.placeOrder(self.contract, order)
        await self.wait(lambda: self.acknowledged.get(order.orderId, 0) > before or any(i == order.orderId for i, _ in self.errors[error_start:]), name)
        rejected = [code for i, code in self.errors[error_start:] if i == order.orderId]
        self.record("check", name=name, status="rejected" if rejected else "acknowledged", codes=rejected)
        await self.ib.reqOpenOrdersAsync()
        observed = next((t for t in self.ib.openTrades() if t.order.orderId == order.orderId), None)
        if omit_oca and not rejected:
            preserved = observed is not None and (observed.order.ocaGroup, observed.order.ocaType) == original_oca
            self.record("check", name=name + "_oca_preserved", status="pass" if preserved else "fail")
            if not preserved:
                raise RuntimeError("Modification did not preserve OCA linkage")
        return not rejected

    async def run(self):
        await self.prepare()
        entry, target, stop, _ = await self.bracket("pending")
        await self.adapter.disconnect()
        await self.connect()
        await self.ib.reqOpenOrdersAsync()
        entry, target, stop = self.refresh(entry, target, stop)
        self.record("check", name="pending_reconnect", status="pass" if any(
            t.order.orderRef == entry.order.orderRef for t in self.ib.openTrades()) else "fail")
        await self.cancel(entry)
        await self.wait(lambda: target.isDone() and stop.isDone(), "pending children canceled")
        self.record("check", name="unfilled_cancel", status="pass")
        entry, target, stop, _ = await self.bracket("gtd", gtd=True)
        await self.wait(entry.isDone, "GTD expires", 90)
        self.record("check", name="gtd_expiry", status="pass" if entry.orderStatus.status in {"Cancelled", "ApiCancelled"} else "fail")
        await self.cleanup()
        entry, target, stop, _ = await self.bracket("filled", fill=True)
        await self.wait(lambda: entry.orderStatus.status == "Filled" and self.position() == 1, "entry fill")
        await self.wait(lambda: stop.orderStatus.status in {"PreSubmitted", "Submitted"}, "protective stop active")
        self.record("check", name="filled_stop_active", status="pass")
        original = Decimal(str(stop.order.auxPrice))

        await self.modify(stop, "auxPrice", original + Decimal('.10'), "tighten_implicit_oca", omit_oca=True)
        await self.modify(stop, "auxPrice", original, "widen_implicit_oca", omit_oca=True)
        await self.adapter.disconnect()
        await self.connect()
        await self.ib.reqOpenOrdersAsync()
        entry, target, stop = self.refresh(entry, target, stop)
        self.record("check", name="filled_reconnect", status="pass" if self.position() == 1 and any(
            t.order.orderRef == stop.order.orderRef for t in self.ib.openTrades()) else "fail")
        bid, _ = await self.quote()
        if await self.modify(target, "lmtPrice", bid - Decimal('.05'), "target_exit"):
            await self.wait(lambda: target.orderStatus.status == "Filled" and self.position() == 0, "target fill")
            await self.wait(stop.isDone, "sibling stop canceled")
            self.record("check", name="target_cancels_stop", status="pass")
        await self.cleanup()
        entry, target, stop, timer = await self.bracket("timed", fill=True, timed=True)
        await self.wait(lambda: timer.orderStatus.status == "Filled" and self.position() == 0, "conditional time exit", 45)
        await self.wait(lambda: stop.isDone() and target.isDone(), "timed siblings canceled")
        self.record("check", name="broker_time_condition", status="pass", exact_1555=False)

    async def partial_and_expiry(self):
        await self.prepare()
        filled, target, stop, _ = await self.bracket("partial_filled", fill=True, gtd=True)
        await self.wait(lambda: filled.orderStatus.status == "Filled" and self.position() == 1, "partial package first lot", 30)
        pending, _, _, _ = await self.bracket("partial_pending")
        await self.cancel(pending)
        await self.ib.reqOpenOrdersAsync()
        filled, target, stop = self.refresh(filled, target, stop)
        assert self.position() == 1 and stop.orderStatus.status in {"PreSubmitted", "Submitted"}
        self.record("check", name="partial_package_cancel_remainder_keeps_stop", status="pass")
        expires = datetime.strptime(filled.order.goodTillDate[:17], "%Y%m%d %H:%M:%S").replace(tzinfo=ET)
        remaining = max(0, (expires - datetime.now(ET)).total_seconds())
        await asyncio.sleep(remaining + 5)
        await self.ib.reqOpenOrdersAsync()
        _, _, stop = self.refresh(filled, target, stop)
        assert self.position() == 1 and stop.orderStatus.status in {"PreSubmitted", "Submitted"}
        self.record("check", name="filled_gtd_entry_expiry_keeps_gtc_stop", status="pass")
        await self.modify(stop, "auxPrice", Decimal(str(filled.orderStatus.avgFillPrice)), "stop_to_entry", omit_oca=True)
        await self.cleanup()

    async def parent_partial(self):
        await self.prepare()
        self.max_shares = 500
        partials = []
        target_qty = 0
        cancel_sent = False
        attempt_name = ""

        def observe(trade):
            nonlocal cancel_sent
            if (attempt_name and trade.order.orderRef == f"{self.prefix}:{attempt_name}:entry"
                    and 0 < trade.orderStatus.filled < target_qty):
                partials.append(trade.orderStatus.filled)
                if not cancel_sent:
                    cancel_sent = True
                    self.adapter.assert_paper_identity()
                    self.ib.cancelOrder(trade.order)

        self.ib.orderStatusEvent += observe
        entry = target = stop = None
        for attempt in range(1, 4):
            await self.quote()
            ask_size = self.last_ask_size
            target_qty = min(self.max_shares, max(101, ask_size + 100)) if ask_size else 250
            cancel_sent = False
            attempt_name = f"parent_partial_{attempt}"
            entry, target, stop, _ = await self.bracket(
                attempt_name, fill=True, passive_ask=True, quantity=target_qty,
            )
            try:
                await self.wait(lambda: entry.orderStatus.filled > 0 or entry.isDone(), "first parent fill", 15)
            except RuntimeError:
                pass
            if 0 < entry.orderStatus.filled < target_qty:
                await self.cancel(entry)
                break
            if entry.orderStatus.filled == 0 and not entry.isDone():
                await self.cancel(entry)
                continue
            break

        if entry is None:
            raise RuntimeError("No partial-fill attempt executed")
        if not entry.isDone():
            await self.cancel(entry)
        await asyncio.sleep(1.0)
        await self.ib.reqPositionsAsync()
        await self.ib.reqOpenOrdersAsync()
        entry, target, stop = self.refresh(entry, target, stop)
        shares = self.position()
        partial = (entry.orderStatus.status in {"Cancelled", "ApiCancelled"}
                   and 0 < shares == entry.orderStatus.filled < target_qty)
        protection = (stop.orderStatus.status in {"PreSubmitted", "Submitted"} and
                      stop.order.parentId == entry.order.orderId and stop.order.totalQuantity == shares)
        self.record("check", name="parent_partial_fill", status="pass" if partial else "not_observed",
                    symbol=self.symbol, requested_quantity=target_qty, partial_quantities=partials)
        self.record("check", name="parent_fill_protection", status="pass" if protection else "fail",
                    test_shares=shares, stop_quantity=stop.order.totalQuantity, target_quantity=target.order.totalQuantity)
        if not partial or not protection:
            raise RuntimeError("Partial parent cancellation with matching protection was not verified")

    async def exact_time_exit(self):
        now = datetime.now(ET)
        self.exit_at = now.replace(hour=15, minute=55, second=0, microsecond=0)
        start_at = self.exit_at - timedelta(seconds=45)
        if now >= start_at:
            raise RuntimeError("Too late to prepare today's exact 15:55 test")
        self.record("check", name="exact_1555_scheduled", status="waiting", starts_at=start_at.isoformat())
        await asyncio.sleep((start_at - now).total_seconds())
        await self.prepare()
        entry, target, stop, timer = await self.bracket("exact1555", fill=True, timed=True)
        await self.wait(lambda: entry.orderStatus.status == "Filled" and self.position() == 1, "exact time entry")
        await self.adapter.disconnect()
        await asyncio.sleep(max(0, (self.exit_at - datetime.now(ET)).total_seconds()) + 5)
        await self.connect()
        fills = await self.ib.reqExecutionsAsync()
        exits = [f for f in fills if f.execution.orderRef == timer.order.orderRef]
        active = [t for t in self.ib.openTrades() if t.order.orderRef.startswith(self.prefix)]
        passed = self.position() == 0 and not active and sum(f.execution.shares for f in exits) == 1
        self.record("check", name="exact_1555_disconnected_exit", status="pass" if passed else "fail",
                    executions_at=[f.execution.time.isoformat() for f in exits], active_test_orders=len(active),
                    remaining_test_shares=self.position())
        if passed:
            self.owns_symbol = False
        else:
            raise RuntimeError("Exact timed exit did not reconcile")

    async def cleanup(self):
        if not self.owns_symbol or self.contract is None or not self.adapter.is_connected():
            return
        fills = await self.ib.reqExecutionsAsync()
        own = {f.execution.execId: f.execution for f in fills if f.execution.orderRef.startswith(self.prefix)}
        expected = sum(e.shares * (1 if e.side == "BOT" else -1) for e in own.values())
        await self.ib.reqPositionsAsync()
        if self.position() != expected or any(t.contract.conId == self.contract.conId and
                not t.order.orderRef.startswith(self.prefix) for t in self.ib.openTrades()):
            raise RuntimeError(f"External {self.symbol} activity detected: refusing cleanup")
        # Diagnostic teardown only: cancel owned orders, then close test shares.
        for trade in self.trades:
            await self.cancel(trade)
        await self.ib.reqPositionsAsync()
        quantity = self.position()
        if quantity < 0 or quantity > self.max_shares:
            raise RuntimeError("Unexpected position: manual review required")
        if quantity:
            trade = self.send(Order(action="SELL", orderType="MKT", totalQuantity=quantity, tif="DAY"), "cleanup")
            await self.wait(lambda: trade.orderStatus.status == "Filled", "cleanup fill")
            await self.ib.reqPositionsAsync()
            await self.wait(lambda: self.position() == 0, "cleanup flat position")
            quantity = self.position()
        self.record("cleanup", remaining_test_shares=quantity, active_test_orders=sum(not t.isDone() for t in self.trades))


async def main(output, scenario, symbol):
    spike = PaperSpike(output, symbol=symbol)
    try:
        await {"standard": spike.run, "partial": spike.partial_and_expiry, "exact-time": spike.exact_time_exit, "parent-partial": spike.parent_partial}[scenario]()
    except (RuntimeError, TimeoutError, OSError) as exc:
        spike.record("failure", error=str(exc))
        raise
    finally:
        try:
            await spike.cleanup()
        finally:
            await spike.adapter.disconnect()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-paper-orders", action="store_true", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--scenario", choices=["standard", "partial", "exact-time", "parent-partial"], default="standard")
    parser.add_argument("--symbol", default="SPY")
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    asyncio.run(main(args.output, args.scenario, args.symbol))

"""Phase 8 quarantine: legacy Assistant methods moved verbatim."""
from __future__ import annotations

import asyncio
import logging
from datetime import date as date_, datetime, timezone
from typing import TYPE_CHECKING, Literal

from ib_async import Contract, Order, PriceCondition
from models.tws_order_capabilities import can_modify_order_type
from models.tws_execution_assistant import (
    BarSnapshot, BarsResponse, InstrumentResult, PaperOrderSubmission,
    TwsFlattenResult, TwsModifyOrderRequest, TwsOrderActionResult,
    TwsOrderPackageLegSubmission, TwsOrderPackagePreview, TwsOrderPackageSubmission,
)
from services.tws_errors import TwsPlaceOrderGuardError, TwsAdvancedRejectError, _advanced_reject_from_raw
from services.tws_field_values import _apply_plan_prices

if TYPE_CHECKING:
    from models.execution_plan import ExecutionPlan

log = logging.getLogger("services.tws_broker_adapter")


class TwsAssistantOrders:
    def __init__(self, adapter) -> None:
        self._a = adapter

    async def search_instruments(self, symbol: str) -> list[InstrumentResult]:
        """Lookup contracts by symbol.

        Tries STK/SMART/USD first; falls back to unconstrained symbol search.
        Returns results sorted with STK SMART USD first.
        Read-only — no orders, no account data, no connections beyond contract details.
        """
        if not self._a._ib.isConnected():
            return []
        try:
            details = await self._a._ib.reqContractDetailsAsync(
                Contract(symbol=symbol, secType="STK", exchange="SMART", currency="USD")
            )
            if not details:
                details = await self._a._ib.reqContractDetailsAsync(Contract(symbol=symbol))
        except (RuntimeError, OSError) as exc:
            log.warning("Instrument search failed for %s: %s", symbol, exc)
            return []

        results = [
            InstrumentResult(
                conid=d.contract.conId,
                symbol=d.contract.symbol,
                sec_type=d.contract.secType,
                exchange=d.contract.exchange,
                primary_exchange=getattr(d.contract, "primaryExchange", "") or "",
                currency=d.contract.currency,
                local_symbol=d.contract.localSymbol or d.contract.symbol,
                company_name=getattr(d, "longName", "") or d.contract.symbol,
            )
            for d in details
        ]
        # STK SMART USD to the front — those are the most useful for equity drafts
        results.sort(key=lambda r: (
            0 if (r.sec_type == "STK" and r.exchange == "SMART" and r.currency == "USD") else 1
        ))
        return results
    async def place_order(
        self,
        plan: "ExecutionPlan",
        *,
        mode: str,
        live_policy: object | None = None,
        advanced_override: list[str] | None = None,
    ) -> PaperOrderSubmission:
        """Submit an order to TWS for a validated plan.

        Re-verifies all execution gates before calling placeOrder() — defense-in-depth
        in case the router check and this call are separated by a race or refactor.
        placeOrder() is synchronous; fill confirmation arrives asynchronously via
        TWS callbacks (visible through reconciliation).

        Awaits 300 ms after placeOrder() to capture any immediate TWS advanced rejects
        before returning. If TWS fires an overridable error, raises TwsAdvancedRejectError
        so the caller can surface the reject payload and prompt the user to override.
        Pass advanced_override codes (from a prior reject) to resubmit with override.
        """
        self._a._ensure_order_mutation_allowed(mode=mode, live_policy=live_policy)
        if plan.status != "valid":
            raise TwsPlaceOrderGuardError("plan_not_valid")

        contract = Contract(conId=plan.conid, symbol=plan.symbol, secType="STK", exchange="SMART", currency="USD")
        order = Order(
            account=self._a.assert_paper_identity(),
            orderRef=f"ORBIT:TWS:{plan.plan_id}:entry",
            action=plan.side,
            orderType=plan.order_type,
            totalQuantity=plan.quantity,
            tif="DAY",
        )
        _apply_plan_prices(order, plan)
        if advanced_override:
            order.advancedErrorOverride = ",".join(advanced_override)

        trade = self._a._ib.placeOrder(contract, order)
        # Wait briefly for TWS to attach an advanced-reject payload if this
        # needs an explicit override. trade.advancedError is ib_async's own
        # signal for that — populated only when TWS actually sends a
        # structured advancedOrderRejectJson, which is categorically
        # different from an ordinary informational warning like error 399's
        # "outside RTH" notice. Checking orderStatus.status here instead
        # (the old approach) was wrong: ib_async classifies 399 as a warning
        # and deliberately sets status to the transient "ValidationError"
        # bookkeeping value while explicitly keeping the order live — that
        # transient value doesn't mean the order was rejected, so treating
        # "not yet back to PreSubmitted" as a reject raced against TWS's own
        # follow-up status correction and produced false positives.
        await asyncio.sleep(0.3)
        if trade.advancedError:
            raise TwsAdvancedRejectError(_advanced_reject_from_raw(None, trade.advancedError))

        # trade.orderStatus.status is typically "" immediately after placeOrder —
        # the real status arrives asynchronously via TWS callbacks.
        broker_status = trade.orderStatus.status or "sent_to_tws"
        return PaperOrderSubmission(
            order_id=trade.order.orderId,
            status=broker_status,
            plan_id=plan.plan_id,
            conid=plan.conid,
            symbol=plan.symbol,
            side=plan.side,
            quantity=plan.quantity,
            order_type=plan.order_type,
            limit_price=plan.limit_price,
            stop_price=plan.stop_price,
            submitted_at=datetime.now(timezone.utc),
        )
    async def place_paper_order(
        self,
        plan: "ExecutionPlan",
        advanced_override: list[str] | None = None,
    ) -> PaperOrderSubmission:
        return await self._a.place_order(plan, mode="paper", advanced_override=advanced_override)
    async def place_order_package(
        self,
        preview: TwsOrderPackagePreview,
        *,
        mode: str,
        live_policy: object | None = None,
        advanced_override: list[str] | None = None,
    ) -> TwsOrderPackageSubmission:
        """Submit a previously previewed order package (e.g. a scale-out ladder).

        Re-runs the same defense-in-depth guard as place_order before building any
        order. Generates every leg's orderId up front via getReqId() so each child
        can carry a valid parentId — mirrors ib_async's own IB.bracketOrder()
        pattern. A package may contain multiple independent parent legs (e.g. one
        per scale-out lot); each child's parentId is resolved by role, never a
        single shared root, since TWS auto-links every order sharing one parentId
        into one OCA-managed cohort regardless of any custom ocaGroup — sharing a
        root across lots would silently merge their otherwise-isolated exits.
        Legs are placed in preview order with transmit=False on every leg except
        the very last, so TWS does not route a partial package.
        """
        self._a._ensure_order_mutation_allowed(mode=mode, live_policy=live_policy)

        contract = Contract(
            conId=preview.conid, symbol=preview.symbol, secType="STK", exchange="SMART", currency="USD"
        )
        order_ids = [self._a._ib.client.getReqId() for _ in preview.legs]
        order_id_by_role = {leg.role: order_ids[i] for i, leg in enumerate(preview.legs)}

        trades = []
        for i, leg in enumerate(preview.legs):
            order = Order(
                account=self._a.assert_paper_identity(),
                orderId=order_ids[i],
                action=leg.side,
                orderType=leg.order_type,
                totalQuantity=leg.quantity,
                tif=leg.tif,
                transmit=leg.transmit,
                orderRef=f"ORBIT:TWS:{preview.package_id}:{leg.role}",
            )
            if leg.limit_price is not None:
                order.lmtPrice = leg.limit_price
            if leg.stop_price is not None:
                order.auxPrice = leg.stop_price
            if leg.trail is not None:
                if leg.trail.mode == "percent":
                    order.trailingPercent = leg.trail.value
                else:
                    order.auxPrice = leg.trail.value
            if leg.limit_offset is not None:
                order.lmtPriceOffset = leg.limit_offset
            if leg.good_till_date is not None:
                order.goodTillDate = leg.good_till_date
            if leg.parent_ref is not None:
                order.parentId = order_id_by_role[leg.parent_ref]
            if leg.oca_group is not None:
                order.ocaGroup = leg.oca_group
                order.ocaType = 1
            if leg.condition_price is not None and leg.condition_is_above is not None:
                order.conditions = [PriceCondition(
                    price=leg.condition_price, conId=preview.conid, exch="SMART", isMore=leg.condition_is_above,
                )]
            if advanced_override:
                order.advancedErrorOverride = ",".join(advanced_override)

            trade = self._a._ib.placeOrder(contract, order)
            trades.append((leg, trade))

        # Wait briefly for TWS to attach an advanced-reject payload on any
        # leg. See place_order()'s comment for why trade.advancedError (not
        # orderStatus.status) is the correct signal here.
        await asyncio.sleep(0.3)
        for leg, trade in trades:
            if trade.advancedError:
                raise TwsAdvancedRejectError(_advanced_reject_from_raw(trade.order.orderId, trade.advancedError))

        legs_out = [
            TwsOrderPackageLegSubmission(
                role=leg.role,
                order_id=trade.order.orderId,
                status=trade.orderStatus.status or "sent_to_tws",
            )
            for leg, trade in trades
        ]
        return TwsOrderPackageSubmission(
            package_id=preview.package_id,
            status=legs_out[0].status,
            order_ids=[leg.order_id for leg in legs_out],
            legs=legs_out,
        )
    def cancel_order(self, order_id: int, *, mode: str = "paper", live_policy: object | None = None) -> TwsOrderActionResult:
        # A generic cancel may remove protection. Phase 2 will classify it by
        # leg role; do not bypass the existing lock for an unknown order here.
        self._a._ensure_order_mutation_allowed(mode=mode, live_policy=live_policy)
        trade = self._a._open_trade_by_order_id(order_id)
        if trade is None:
            raise TwsPlaceOrderGuardError("order_not_found")
        if trade.order.account and trade.order.account != self._a.assert_paper_identity():
            raise TwsPlaceOrderGuardError("not_paper_account")
        self._a._ib.cancelOrder(trade.order)
        status_text = trade.orderStatus.status or "cancel_requested"
        return TwsOrderActionResult(
            order_id=order_id,
            status=status_text,
            action="cancel",
            message="Cancel request sent to TWS.",
        )
    async def modify_order(
        self,
        order_id: int,
        req: TwsModifyOrderRequest,
        *,
        mode: str = "paper",
        live_policy: object | None = None,
        advanced_override: list[str] | None = None,
    ) -> TwsOrderActionResult:
        self._a._ensure_order_mutation_allowed(mode=mode, live_policy=live_policy)
        trade = self._a._open_trade_by_order_id(order_id)
        if trade is None:
            raise TwsPlaceOrderGuardError("order_not_found")
        if trade.order.account and trade.order.account != self._a.assert_paper_identity():
            raise TwsPlaceOrderGuardError("not_paper_account")
        if not can_modify_order_type(trade.order.orderType):
            raise TwsPlaceOrderGuardError("unsupported_order_type")
        if trade.order.ocaGroup:
            # IBKR rejects revising an order that carries an explicit ocaGroup
            # (error 10326 "OCA group revision is not allowed") — and the
            # rejected resubmission cancels the order rather than leaving it
            # untouched. Bracket legs are unaffected (TWS auto-links those via
            # shared parentId, no explicit ocaGroup on the order), but scale-out
            # target/stop/moc_fallback legs all set one. Guard here so this is
            # refused before ever calling placeOrder(), for every caller.
            raise TwsPlaceOrderGuardError("oca_group_modify_unsupported")
        if req.quantity <= 0:
            raise TwsPlaceOrderGuardError("invalid_quantity")
        if trade.order.orderType in ("LMT", "STP LMT"):
            if not (req.limit_price and req.limit_price > 0):
                raise TwsPlaceOrderGuardError("invalid_limit_price")
        if trade.order.orderType in ("STP", "STP LMT"):
            if not (req.stop_price and req.stop_price > 0):
                raise TwsPlaceOrderGuardError("invalid_stop_price")

        # Mutate trade.order in place rather than placeOrder()-ing a copy.copy().
        # ib_async's IB.placeOrder() treats a matching orderId as a modify and
        # returns the SAME tracked Trade — it does not copy the passed-in
        # Order's fields onto trade.order itself (that only happens if/when
        # TWS echoes the change back via an openOrder callback, which isn't
        # reliable for a plain price/qty modify). Passing a detached copy left
        # trade.order — the object get_reconciliation() reads — silently
        # stuck on the pre-modify price: the modify reported success and TWS
        # accepted it, but Orbit's own state never picked up the new price.
        trade.order.totalQuantity = req.quantity
        if req.limit_price is not None:
            trade.order.lmtPrice = req.limit_price
        if req.stop_price is not None:
            trade.order.auxPrice = req.stop_price
        if advanced_override:
            trade.order.advancedErrorOverride = ",".join(advanced_override)

        # trade is reused across this order's whole lifetime (unlike place_order's
        # always-fresh Trade), so a stale advancedError from an earlier call could
        # otherwise cause a false positive here — clear it before this attempt.
        trade.advancedError = ""
        trade.order.account = self._a.assert_paper_identity()
        result = self._a._ib.placeOrder(trade.contract, trade.order)
        # See place_order()'s comment for why trade.advancedError (not
        # orderStatus.status) is the correct reject signal.
        await asyncio.sleep(0.3)
        if trade.advancedError:
            raise TwsAdvancedRejectError(_advanced_reject_from_raw(order_id, trade.advancedError))

        status_text = result.orderStatus.status or "modify_requested"
        return TwsOrderActionResult(
            order_id=order_id,
            status=status_text,
            action="modify",
            message="Modify request sent to TWS.",
        )
    async def flatten_position(
        self, conid: int, *, mode: str = "paper", live_policy: object | None = None,
    ) -> TwsFlattenResult:
        """Cancel every working order on a conid, then market-close whatever remains.

        Kills all sides (not just exits) — a working add-to-position order is
        just as inconsistent with "flatten" as a stale stop would be. Cancels
        are confirmed one by one before any close order is placed: an exit
        filling instead of cancelling during the race must never be layered
        with a second market order for the same shares.
        """
        self._a._ensure_order_mutation_allowed(mode=mode, live_policy=live_policy, reducing=True)
        account = self._a.assert_paper_identity()
        trades = [
            t for t in self._a._ib.openTrades()
            if t.contract.conId == conid and (not t.order.account or t.order.account == account)
        ]
        canceled_order_ids: list[int] = []
        for trade in trades:
            if trade.isDone():
                continue
            self._a._ib.cancelOrder(trade.order)
            canceled_order_ids.append(trade.order.orderId)

        # Poll rather than await cancelledEvent directly: a trade may fill
        # instead of cancel during the race, which never fires cancelledEvent
        # at all — isDone() is true for either outcome (Cancelled or Filled),
        # so polling it is the one check that can't hang on that race.
        deadline = asyncio.get_event_loop().time() + 5.0
        for trade in trades:
            while not trade.isDone():
                if asyncio.get_event_loop().time() >= deadline:
                    raise TwsPlaceOrderGuardError("flatten_cancel_timeout")
                await asyncio.sleep(0.1)

        # A fill's position update can arrive one message behind its
        # orderStatus — isDone() flipping doesn't guarantee positions() has
        # caught up yet. A short settle beat costs 0.3s on a panic button;
        # sizing the close from a stale quantity costs a double market order.
        await asyncio.sleep(0.3)

        # Re-read the position fresh — an exit may have filled during the
        # cancel race, so the pre-cancel quantity could now be stale.
        if self._a.assert_paper_identity() != account:
            raise TwsPlaceOrderGuardError("not_paper_account")
        pos = next((
            p for p in self._a._ib.positions()
            if p.contract.conId == conid and p.account == account
        ), None)
        if pos is None or pos.position == 0:
            return TwsFlattenResult(
                conid=conid,
                canceled_order_ids=canceled_order_ids,
                close_order_id=None,
                closed_quantity=0,
                side=None,
                status="already_flat",
                message="Position was already flat after cancels settled.",
            )

        side: Literal["BUY", "SELL"] = "SELL" if pos.position > 0 else "BUY"
        quantity = abs(pos.position)
        contract = Contract(conId=conid, symbol=pos.contract.symbol, secType="STK", exchange="SMART", currency="USD")
        order = Order(account=self._a.assert_paper_identity(), action=side, orderType="MKT", totalQuantity=quantity, tif="DAY", orderRef=f"ORBIT:TWS:FLATTEN:{conid}")

        trade = self._a._ib.placeOrder(contract, order)
        # Same advanced-reject wait as place_order() — see its comment for why
        # trade.advancedError (not orderStatus.status) is the correct signal.
        await asyncio.sleep(0.3)
        if trade.advancedError:
            raise TwsAdvancedRejectError(_advanced_reject_from_raw(trade.order.orderId, trade.advancedError))

        status_text = trade.orderStatus.status or "sent_to_tws"
        return TwsFlattenResult(
            conid=conid,
            canceled_order_ids=canceled_order_ids,
            close_order_id=trade.order.orderId,
            closed_quantity=quantity,
            side=side,
            status=status_text,
            message=f"Canceled {len(canceled_order_ids)} working order(s); sent MKT {side} {quantity} to close.",
        )
    async def get_bars(self, conid: int, timeframe: str) -> BarsResponse:
        """Fetch read-only OHLCV bars for a conid at the requested timeframe.

        Returns an empty bars list when not connected or on any fetch error —
        the caller treats an empty list as "unavailable" without raising.
        Read-only: no order actions, no account data.
        """
        if not self._a._ib.isConnected():
            return BarsResponse(conid=conid, timeframe=timeframe)

        bar_size, duration = self._a._TF_MAP[timeframe]  # router validates; KeyError here is a bug
        contract = Contract(conId=conid, secType="STK", exchange="SMART", currency="USD")
        try:
            raw = await self._a._ib.reqHistoricalDataAsync(
                contract,
                endDateTime="",
                durationStr=duration,
                barSizeSetting=bar_size,
                whatToShow="TRADES",
                useRTH=True,
                formatDate=1,
                keepUpToDate=False,
                timeout=30,
            )
        except (RuntimeError, OSError, asyncio.TimeoutError) as exc:
            log.warning("Bars fetch failed conid=%s tf=%s: %r", conid, timeframe, exc)
            return BarsResponse(conid=conid, timeframe=timeframe)

        bars: list[BarSnapshot] = []
        for bar in raw:
            try:
                d = bar.date
                if isinstance(d, datetime):
                    t = int(d.timestamp())
                elif isinstance(d, date_):
                    t = int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp())
                else:
                    continue
                bars.append(BarSnapshot(
                    time=t, open=bar.open, high=bar.high,
                    low=bar.low, close=bar.close, volume=bar.volume,
                ))
            except (TypeError, ValueError, AttributeError, OverflowError):
                continue

        return BarsResponse(conid=conid, timeframe=timeframe, bars=bars)

"""Orbit engine order lifecycle over adapter-owned state and gates."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo
from ib_async import Contract, Order, TimeCondition, Trade
from domain.option_management import is_managed_option_ref, verified_option_exit_market
from exceptions import IBKRError
from models.option_management import OptionExitObservation
from services.tws_account_scope import verify_trading_identity
from services.tws_bag_orders import build_managed_option_contract, managed_option_exit_exchange
from services.tws_errors import EngineSubmissionInterruptedError, TwsPlaceOrderGuardError
from services.latency_trace import mark_place_order


class TwsEngineOrders:
    def __init__(self, adapter) -> None:
        self._a = adapter

    @staticmethod
    def _validate_engine_package(metadata, legs):
        from services.tws_bag_orders import validate_bag_spread_package
        if not legs:
            raise TwsPlaceOrderGuardError("empty_order_package")

        sec_type = metadata.get("secType")
        if sec_type not in {"STK", "OPT", "BAG"} or metadata.get("currency") != "USD":
            raise TwsPlaceOrderGuardError("unsupported_instrument")
        if sec_type == "BAG":
            validate_bag_spread_package(metadata, legs)
            return sec_type
        if sec_type == "OPT":
            if (
                len(legs) != 1
                or legs[0].get("action") != "BUY"
                or legs[0].get("order_type") != "LMT"
                or legs[0].get("parent_role") is not None
                or legs[0].get("time_condition") is not None
                or legs[0].get("execution_style") == "midprice"
            ):
                raise TwsPlaceOrderGuardError("option_brackets_unsupported")
        return sec_type

    @staticmethod
    def _engine_contract(conid, metadata, sec_type):
        if sec_type == "BAG":
            from services.tws_bag_orders import build_bag_contract
            return build_bag_contract(metadata)
        if sec_type == "OPT":
            return Contract(
                conId=conid,
                symbol=str(metadata.get("symbol") or ""),
                secType="OPT",
                exchange="SMART",
                currency="USD",
                lastTradeDateOrContractMonth=str(metadata.get("expiry") or ""),
                strike=float(metadata["strike"]),
                right=str(metadata.get("right") or ""),
                multiplier=str(metadata.get("multiplier") or "100"),
            )
        primary = str(metadata.get("listingExchange") or "")
        kwargs = {
            "conId": conid,
            "symbol": str(metadata.get("symbol") or ""),
            "secType": "STK",
            "exchange": "SMART",
            "currency": "USD",
        }
        if primary and primary != "SMART":
            kwargs["primaryExchange"] = primary
        return Contract(**kwargs)

    def build_whatif_entry(self, *, conid: int, metadata: dict, legs: list[dict], account: str):
        from services.plan_values import is_entry_role
        sec_type = self._validate_engine_package(metadata, legs)
        contract = self._engine_contract(conid, metadata, sec_type)
        entry_legs = [l for l in legs if is_entry_role(str(l.get("role") or ""))] or [legs[0]]
        total_qty = sum(float(l["quantity"]) for l in entry_legs)
        leg = {**entry_legs[0], "quantity": total_qty, "transmit": True}
        order_id = self._a._ib.client.getReqId()
        if sec_type == "BAG":
            from constants.index_contracts import get_index_spec
            from services.tws_bag_orders import build_bag_limit_order
            spec = get_index_spec(str(metadata.get("symbol") or ""))
            if spec and spec.exchange:
                contract.exchange = spec.exchange
                for cl in contract.comboLegs or []:
                    cl.exchange = spec.exchange
            return contract, build_bag_limit_order(account, order_id, leg)
        eastern = ZoneInfo("America/New_York")
        return contract, self._engine_leg_order(account, order_id, {leg["role"]: order_id}, eastern, leg)

    @staticmethod
    def _engine_leg_order(account, order_id, order_id_by_role, eastern, leg):
        order = Order(
            account=account,
            orderId=order_id,
            action=leg["action"],
            orderType=leg["order_type"],
            totalQuantity=leg["quantity"],
            tif=leg["tif"],
            transmit=bool(leg["transmit"]),
            outsideRth=False,
            orderRef=leg["order_ref"],
            ocaGroup="",
            ocaType=0,
        )
        if leg.get("limit") is not None:
            order.lmtPrice = float(leg["limit"])
        elif leg["order_type"] == "LMT" and leg.get("price") is not None:
            order.lmtPrice = float(leg["price"])
        if leg.get("trigger") is not None:
            order.auxPrice = float(leg["trigger"])
        elif leg["order_type"] == "STP" and leg.get("price") is not None:
            order.auxPrice = float(leg["price"])
        if leg.get("tif") == "GTD" and leg.get("expires_at"):
            expires = datetime.fromisoformat(leg["expires_at"]).astimezone(eastern)
            order.goodTillDate = expires.strftime("%Y%m%d %H:%M:%S US/Eastern")
        if leg.get("parent_role") is not None:
            order.parentId = order_id_by_role[leg["parent_role"]]
        if leg.get("time_condition"):
            order.conditions = [TimeCondition(isMore=True, time=leg["time_condition"])]
        style = leg.get("execution_style") or "standard"
        if style in ("adaptive_normal", "adaptive_urgent"):
            from ib_async import TagValue
            order.algoStrategy = "Adaptive"
            order.algoParams = [TagValue("adaptivePriority", "Urgent" if style == "adaptive_urgent" else "Normal")]
        elif style == "midprice" and order.orderType == "LMT" and leg.get("sec_type", "STK") == "STK":
            order.orderType = "MIDPRICE"

        return order

    @staticmethod
    def _assert_no_advanced_reject(trades, sent_refs):
        for _, trade in trades:
            if getattr(trade, "advancedError", ""):
                raise EngineSubmissionInterruptedError(
                    f"Broker returned an advanced reject after submission: {trade.advancedError}",
                    sent_refs=sent_refs,
                )

    def _place_engine_legs(self, contract, account, legs):
        order_ids = [self._a._ib.client.getReqId() for _ in legs]
        order_id_by_role = {leg["role"]: order_ids[i] for i, leg in enumerate(legs)}
        eastern = ZoneInfo("America/New_York")
        trades: list[tuple[dict, Trade]] = []
        sent_refs: list[str] = []

        for i, leg in enumerate(legs):
            order = self._engine_leg_order(account, order_ids[i], order_id_by_role, eastern, leg)

            try:
                mark_place_order()
                trade = self._a._ib.placeOrder(contract, order)
            except (OSError, RuntimeError, ValueError) as exc:
                raise EngineSubmissionInterruptedError(
                    "Broker submission was interrupted. Reconnect and reconcile before retrying.",
                    sent_refs=[*sent_refs, leg["order_ref"]],
                ) from exc
            sent_refs.append(leg["order_ref"])
            trades.append((leg, trade))

        return trades, sent_refs

    def _cancel_own_orders(self, account, cancel_order_ids):
        trades = [self._a._open_trade_by_order_id(oid) for oid in cancel_order_ids]
        if any(t and is_managed_option_ref(t.order.orderRef) for t in trades):
            raise TwsPlaceOrderGuardError("use_managed_option_cancel")
        canceled = []
        for oid, trade in zip(cancel_order_ids, trades):
            if trade is None:
                continue
            if trade.order.account and trade.order.account != account:
                raise TwsPlaceOrderGuardError("not_paper_account")
            self._a._ib.cancelOrder(trade.order)
            canceled.append(oid)
        return canceled

    async def submit_engine_package(
        self, *, conid: int, metadata: dict, legs: list[dict],
    ) -> list[dict]:
        """Submit an engine package (parent-linked stock brackets or single-leg long option)."""
        mode = "paper" if metadata.get("paper_only") else None
        account = self._a._ensure_order_mutation_allowed(mode=mode, reducing=False)
        sec_type = self._validate_engine_package(metadata, legs)
        contract = self._engine_contract(conid, metadata, sec_type)

        trades, sent_refs = self._place_engine_legs(contract, account, legs)
        self._assert_no_advanced_reject(trades, sent_refs)

        return [
            {
                "role": leg["role"],
                "order_ref": leg["order_ref"],
                "order_id": trade.order.orderId,
                "status": trade.orderStatus.status or "sent_to_tws",
            }
            for leg, trade in trades
        ]
    def cancel_engine_order(self, order_id: int, *, expected_order_ref: str) -> dict:
        """Risk-reducing cancel for an unfilled Orbit entry leg; allowed while trading is locked."""
        account = self._a._ensure_order_mutation_allowed(reducing=True)
        trade = self._a._open_trade_by_order_id(order_id)
        if trade is None:
            raise TwsPlaceOrderGuardError("order_not_found")
        if trade.order.account and trade.order.account != account:
            raise TwsPlaceOrderGuardError("account_mismatch")
        if trade.order.orderRef != expected_order_ref:
            raise TwsPlaceOrderGuardError("order_ref_mismatch")
        if is_managed_option_ref(expected_order_ref):
            raise TwsPlaceOrderGuardError("use_managed_option_cancel")
        self._a._ib.cancelOrder(trade.order)
        return {
            "order_id": order_id,
            "order_ref": expected_order_ref,
            "status": trade.orderStatus.status or "cancel_requested",
        }
    def modify_engine_stop(
        self, order_id: int, *, expected_order_ref: str, new_stop: float, reducing: bool,
    ) -> dict:
        """Modify a proven parent-linked protective stop in place (same orderId, never cancel-and-replace)."""
        account = self._a._ensure_order_mutation_allowed(reducing=reducing)
        trade = self._a._open_trade_by_order_id(order_id)
        if trade is None:
            raise TwsPlaceOrderGuardError("order_not_found")
        if trade.order.account and trade.order.account != account:
            raise TwsPlaceOrderGuardError("account_mismatch")
        if trade.order.orderRef != expected_order_ref:
            raise TwsPlaceOrderGuardError("order_ref_mismatch")
        if trade.order.orderType not in {"STP", "TRAIL", "TRAIL LIMIT"} or trade.order.action not in {"SELL", "BUY"}:
            raise TwsPlaceOrderGuardError("unsupported_stop_order")
        # Phase 2 paper evidence: parent-linked bracket stops accept same-ID modification
        # when explicit OCA fields are omitted; standalone explicit-OCA orders return error 10326.
        if not getattr(trade.order, "parentId", 0) and getattr(trade.order, "ocaGroup", ""):
            raise TwsPlaceOrderGuardError("oca_group_modify_unsupported")
        trade.order.orderType = "STP"
        trade.order.auxPrice = float(new_stop)
        trade.order.trailingPercent = None
        trade.order.lmtPriceOffset = None
        if getattr(trade.order, "parentId", 0):
            trade.order.ocaGroup = ""
            trade.order.ocaType = 0
        trade.order.account = account
        trade.advancedError = ""
        result = self._a._ib.placeOrder(trade.contract, trade.order)
        return {
            "order_id": order_id,
            "order_ref": expected_order_ref,
            "stop_price": float(new_stop),
            "status": result.orderStatus.status or "modify_requested",
        }

    def modify_engine_stop_quantity(
        self, order_id: int, *, expected_order_ref: str, new_quantity: float,
    ) -> dict:
        """Resize a surviving parent-linked protective stop in place after a partial trim."""
        account = self._a._ensure_order_mutation_allowed(reducing=True)
        trade = self._a._open_trade_by_order_id(order_id)
        if trade is None:
            raise TwsPlaceOrderGuardError("order_not_found")
        if trade.order.account and trade.order.account != account:
            raise TwsPlaceOrderGuardError("account_mismatch")
        if trade.order.orderRef != expected_order_ref:
            raise TwsPlaceOrderGuardError("order_ref_mismatch")
        if trade.order.orderType not in {"STP", "TRAIL", "TRAIL LIMIT"}:
            raise TwsPlaceOrderGuardError("unsupported_stop_order")
        trade.order.totalQuantity = float(new_quantity)
        if getattr(trade.order, "parentId", 0):
            trade.order.ocaGroup = ""
            trade.order.ocaType = 0
        trade.order.account = account
        trade.advancedError = ""
        result = self._a._ib.placeOrder(trade.contract, trade.order)
        return {
            "order_id": order_id,
            "order_ref": expected_order_ref,
            "quantity": float(new_quantity),
            "status": result.orderStatus.status or "modify_requested",
        }

    def modify_engine_stop_trailing(
        self,
        order_id: int,
        *,
        expected_order_ref: str,
        order_type: str,
        trail_amount: float | None,
        trail_percent: float | None,
        limit_offset: float | None,
    ) -> dict:
        """Convert an existing protective stop in place to IBKR server-side TRAIL or TRAIL LIMIT."""
        account = self._a._ensure_order_mutation_allowed(reducing=True)
        trade = self._a._open_trade_by_order_id(order_id)
        if trade is None:
            raise TwsPlaceOrderGuardError("order_not_found")
        if trade.order.account and trade.order.account != account:
            raise TwsPlaceOrderGuardError("account_mismatch")
        if trade.order.orderRef != expected_order_ref:
            raise TwsPlaceOrderGuardError("order_ref_mismatch")
        trade.order.orderType = order_type
        if trail_amount is not None:
            trade.order.auxPrice = float(trail_amount)
            trade.order.trailingPercent = None
        else:
            trade.order.trailingPercent = float(trail_percent)
        if order_type == "TRAIL LIMIT" and limit_offset is not None:
            trade.order.lmtPriceOffset = float(limit_offset)
        if getattr(trade.order, "parentId", 0):
            trade.order.ocaGroup = ""
            trade.order.ocaType = 0
        trade.order.account = account
        trade.advancedError = ""
        result = self._a._ib.placeOrder(trade.contract, trade.order)
        return {
            "order_id": order_id,
            "order_ref": expected_order_ref,
            "order_type": order_type,
            "status": result.orderStatus.status or "modify_requested",
        }

    async def exit_engine_position(
        self, *, conid: int, metadata: dict, quantity: float, order_ref: str, cancel_order_ids: list[int], action: str = "SELL",
    ) -> dict:
        """Risk-reducing market exit for an Orbit trade: cancel only its own working orders, then submit MKT."""
        account = self._a._ensure_order_mutation_allowed(reducing=True)
        canceled = self._cancel_own_orders(account, cancel_order_ids)
        sec_type = metadata.get("secType") or "STK"
        contract = self._engine_contract(conid, metadata, sec_type)
        order = Order(
            account=account,
            orderId=self._a._ib.client.getReqId(),
            action=action,
            orderType="MKT",
            totalQuantity=float(quantity),
            tif="DAY",
            transmit=True,
            outsideRth=False,
            orderRef=order_ref,
        )
        trade = self._a._ib.placeOrder(contract, order)
        return {
            "order_id": trade.order.orderId,
            "order_ref": order_ref,
            "quantity": float(quantity),
            "canceled_order_ids": canceled,
            "status": trade.orderStatus.status or "sent_to_tws",
        }

    def _paper_exit_account(self, expected_account):
        if self._a.assert_paper_identity() != expected_account or (
            self._a._ensure_order_mutation_allowed(mode="paper", reducing=True) != expected_account
        ):
            raise TwsPlaceOrderGuardError("account_mismatch")

    def _assert_option_exit_positions(self, record, account):
        ids = record["contract_ids"]
        snapshot = self._a._ib.positions()
        for index, conid in enumerate(ids):
            positions = [p for p in snapshot if p.contract.conId == conid and p.position]
            expected = record["open_quantity"] * (1 if index == 0 else -1)
            if (len(positions) != 1 or positions[0].account != account or positions[0].contract.secType != "OPT"
                    or Decimal(str(positions[0].position)) != expected):
                raise TwsPlaceOrderGuardError("option_position_changed")
        for trade in self._a._ib.openTrades():
            contract = trade.contract
            if contract.secType == "BAG":
                combo = {leg.conId for leg in (contract.comboLegs or [])}
                if not combo or combo.intersection(ids):
                    raise TwsPlaceOrderGuardError("overlapping_option_order")
            elif contract.conId in ids:
                raise TwsPlaceOrderGuardError("overlapping_option_order")

    async def submit_managed_option_exit(self, record: dict, expected_account: str) -> OptionExitObservation:
        self._paper_exit_account(expected_account)
        exchange = await managed_option_exit_exchange(self._a, expected_account, record["contract_ids"])
        if exchange != record["exchange"]:
            raise TwsPlaceOrderGuardError("option_exit_route_changed")
        await self._verify_option_exit_price(record)
        self._paper_exit_account(expected_account)
        confirmation = record.get("confirmation_expires_at")
        if not confirmation or datetime.now(timezone.utc) >= datetime.fromisoformat(confirmation):
            raise TwsPlaceOrderGuardError("option_exit_preview_expired")
        if self._a._storage_error or not is_managed_option_ref(record["order_ref"]):
            raise TwsPlaceOrderGuardError("broker_log_unavailable")
        quantity = record["quantity"]
        limit = Decimal(record["limit_price"])
        if type(quantity) is not int or not 0 < quantity <= record["open_quantity"] or not limit.is_finite() or limit <= 0:
            raise TwsPlaceOrderGuardError("invalid_option_exit_order")
        self._assert_option_exit_positions(record, expected_account)
        contract = build_managed_option_contract(record)
        order = Order(account=expected_account, orderId=self._a._ib.client.getReqId(), action="SELL", orderType="LMT",
                      lmtPrice=float(limit), totalQuantity=quantity, tif="DAY",
                      transmit=True, outsideRth=False, orderRef=record["order_ref"])
        try:
            trade = self._a._ib.placeOrder(contract, order)
        except Exception as exc:
            raise EngineSubmissionInterruptedError("The broker did not confirm the option exit.",
                                                   sent_refs=[record["order_ref"]]) from exc
        return _option_exit_observation(trade)

    async def _verify_option_exit_price(self, record):
        try:
            metadata = {"secType": "OPT", "currency": "USD", "symbol": record["symbol"]}
            quotes = await asyncio.gather(*(self._a.get_quote(conid, contract_info=metadata) for conid in record["contract_ids"]))
            book = verified_option_exit_market(quotes, datetime.now(timezone.utc))
        except (IBKRError, ValueError, RuntimeError, TimeoutError) as exc:
            raise TwsPlaceOrderGuardError("option_exit_quote_changed") from exc
        if book != (Decimal(record["bid"]), Decimal(record["ask"])):
            raise TwsPlaceOrderGuardError("option_exit_quote_changed")

    async def managed_option_exit_observation(self, record: dict, expected_account: str) -> OptionExitObservation | None:
        if self._a.assert_paper_identity() != expected_account:
            raise TwsPlaceOrderGuardError("account_mismatch")
        trades = [trade for trade in self._a._ib.trades() if trade.order.orderRef == record["order_ref"]]
        if not trades:
            completed = await self._a._await_data(self._a._ib.reqCompletedOrdersAsync(apiOnly=True))
            trades = [trade for trade in completed if trade.order.orderRef == record["order_ref"]]
        if self._a.assert_paper_identity() != expected_account:
            raise TwsPlaceOrderGuardError("account_mismatch")
        if len(trades) != 1 or not _matches_option_exit(trades[0], record, expected_account):
            return None
        return _option_exit_observation(trades[0])

    def cancel_managed_option_exit(self, record: dict, expected_account: str, order_id: int) -> None:
        self._paper_exit_account(expected_account)
        trade = self._a._open_trade_by_order_id(order_id)
        if (not trade or trade.order.clientId != self._a._client_id
                or not _matches_option_exit(trade, record, expected_account)
                or trade.orderStatus.status.casefold() not in {"submitted", "presubmitted"}):
            raise TwsPlaceOrderGuardError("option_exit_order_changed")
        self._a._ib.cancelOrder(trade.order)

    def protect_holding_stop(self, *, conid: int, metadata: dict, quantity: float, stop_price: float) -> dict:
        """Risk-reducing GTC protective stop for an unprotected stock holding (never options)."""
        account = self._a._ensure_order_mutation_allowed(reducing=True)
        if metadata.get("secType") != "STK" or metadata.get("currency") != "USD":
            raise TwsPlaceOrderGuardError("option_brackets_unsupported")
        contract = Contract(
            conId=conid,
            symbol=str(metadata.get("symbol") or ""),
            secType="STK",
            exchange="SMART",
            currency="USD",
        )
        order_ref = f"ORBIT:HOLD:{conid}:stop"
        order = Order(
            account=account,
            orderId=self._a._ib.client.getReqId(),
            action="SELL",
            orderType="STP",
            auxPrice=float(stop_price),
            totalQuantity=float(quantity),
            tif="GTC",
            transmit=True,
            outsideRth=False,
            orderRef=order_ref,
        )
        trade = self._a._ib.placeOrder(contract, order)
        return {
            "order_id": trade.order.orderId,
            "order_ref": order_ref,
            "stop_price": float(stop_price),
            "quantity": float(quantity),
            "status": trade.orderStatus.status or "sent_to_tws",
        }
    def cancel_working_order(self, order_id: int, *, reducing: bool) -> dict:
        """Cancel a non-Orbit working order; removing a protective stop requires reducing=False."""
        account = self._a._ensure_order_mutation_allowed(reducing=reducing)
        trade = self._a._open_trade_by_order_id(order_id)
        if trade is None:
            raise TwsPlaceOrderGuardError("order_not_found")
        if trade.order.account and trade.order.account != account:
            raise TwsPlaceOrderGuardError("account_mismatch")
        if is_managed_option_ref(trade.order.orderRef):
            raise TwsPlaceOrderGuardError("use_managed_option_cancel")
        status = trade.orderStatus.status.casefold()
        if status in {"pendingcancel", "cancelled", "apicancelled", "filled", "inactive"}:
            return {"order_id": order_id, "status": trade.orderStatus.status}
        if status == "pendingsubmit" and not trade.order.transmit:
            raise TwsPlaceOrderGuardError("order_not_transmitted")
        self._a._ib.cancelOrder(trade.order)
        return {
            "order_id": order_id,
            "status": trade.orderStatus.status or "cancel_requested",
        }

    def working_order_status(self, order_id: int) -> str | None:
        account = verify_trading_identity(self._a)
        trade = next((trade for trade in self._a._ib.trades()
                      if trade.order.orderId == order_id and trade.order.account == account), None)
        return (trade.orderStatus.status or None) if trade is not None else None


def _matches_option_exit(trade, record, account):
    order, contract = trade.order, trade.contract
    if (
        order.account != account or order.orderRef != record["order_ref"] or order.action != "SELL"
        or order.orderType != "LMT" or order.tif != "DAY" or Decimal(str(order.totalQuantity)) != record["quantity"]
        or Decimal(str(order.lmtPrice)) != Decimal(record["limit_price"])
    ):
        return False
    ids = record["contract_ids"]
    if len(ids) == 1:
        return contract.secType == "OPT" and contract.conId == ids[0]
    legs = [(leg.conId, leg.action, leg.ratio, leg.exchange) for leg in (contract.comboLegs or [])]
    exchange = record["exchange"]
    return (contract.secType == "BAG" and contract.exchange == exchange
            and legs == [(ids[0], "BUY", 1, exchange), (ids[1], "SELL", 1, exchange)])


def _option_exit_observation(trade):
    filled = getattr(trade.orderStatus, "filled", None)
    return OptionExitObservation(order_id=trade.order.orderId, status=trade.orderStatus.status or "Unknown",
                                 filled=Decimal(str(filled)) if filled is not None else None)

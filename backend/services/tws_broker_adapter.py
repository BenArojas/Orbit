from __future__ import annotations

import asyncio
import copy
import json
import logging
import math
import re
from datetime import date as date_, datetime, timezone
from zoneinfo import ZoneInfo

from typing import TYPE_CHECKING, Literal

from fastapi import WebSocket
from ib_async import IB, Contract, Fill, Order, PnL, PnLSingle, PriceCondition, TimeCondition, Trade
from starlette.websockets import WebSocketState

from models.broker_session import BrokerSessionMode
from models.tws_order_capabilities import can_modify_order_type
from services.tws_order_packages import derive_package_warnings
from exceptions import IBKRConnectionError, IBKRRequestError
from services.market_data_quality import quote_quality

if TYPE_CHECKING:
    from models.execution_plan import ExecutionPlan
from models.tws_execution_assistant import (
    BarSnapshot,
    BarsResponse,
    InstrumentResult,
    MarketDataType,
    OrderSnapshot,
    PAPER_PORTS,
    PaperOrderSubmission,
    PositionSnapshot,
    QuoteSnapshot,
    ReconciliationSnapshot,
    TwsFlattenResult,
    ReconciliationSummary,
    TwsAdapterState,
    TwsAdvancedReject,
    TwsBarUpdateEvent,
    TwsDepthLevel,
    TwsDepthUpdateEvent,
    TwsFillEvent,
    TwsModifyOrderRequest,
    TwsOrderActionResult,
    TwsOrderPackageLegSubmission,
    TwsOrderPackagePreview,
    TwsOrderPackageSubmission,
    TwsQuoteStreamEvent,
    TwsReconChangedEvent,
    TwsStreamStatusEvent,
    TwsStreamSubscribeRequest,
    TwsStatusResponse,
)

log = logging.getLogger(__name__)


class TwsPlaceOrderGuardError(Exception):
    """Raised before placeOrder() when a pre-submit guard fails deterministically.

    The order was never sent to TWS — the outcome is not ambiguous.
    error_code matches Orbit's typed error vocabulary for the router to map.
    """

    def __init__(self, error_code: str) -> None:
        super().__init__(error_code)
        self.error_code = error_code


class TwsAdvancedRejectError(Exception):
    """Raised when TWS returns an overridable advanced reject during placeOrder."""

    def __init__(self, reject: TwsAdvancedReject) -> None:
        super().__init__(reject.reason)
        self.reject = reject


class EngineSubmissionInterruptedError(IBKRConnectionError):
    """Raised when a Phase 5 engine submission fails after at least one broker call."""

    def __init__(self, message: str, *, sent_refs: list[str]) -> None:
        super().__init__(message)
        self.sent_refs = sent_refs


def _advanced_reject_from_raw(order_id: int | None, raw: str) -> TwsAdvancedReject:
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, TypeError, ValueError):
        return TwsAdvancedReject(order_id=order_id, reason="TWS rejected the order.", override_codes=[], raw=raw)

    codes: list[str] = []
    if isinstance(parsed, dict):
        for key in ("8229", "errorCode", "code", "override", "overrideCode"):
            value = parsed.get(key)
            if isinstance(value, str) and value:
                codes.extend(part.strip() for part in value.split(",") if part.strip())
        reason = str(
            parsed.get("message") or parsed.get("errorMsg") or parsed.get("reason")
            or "TWS rejected the order."
        )
        return TwsAdvancedReject(
            order_id=order_id, reason=reason, override_codes=sorted(set(codes)), raw=parsed
        )
    return TwsAdvancedReject(order_id=order_id, reason="TWS rejected the order.", override_codes=[], raw=raw)

_IBKR_UNSET = 1.7976931348623157e+308
# IBKR paper IDs are "DU" plus digits, optionally with one letter after "DU"
# (observed on a real paper Gateway). Live accounts begin with "U".
PAPER_ACCOUNT_PATTERN = re.compile(r"DU[A-Z]?[0-9]+")
_MDT_MAP: dict[int, str] = {1: "live", 2: "frozen", 3: "delayed", 4: "delayed_frozen"}

# IBKR codes that are expected market-data permission responses, not real errors.
# 10089: no live subscription, delayed data may be available.
# 10090: partial subscription.
# 10197: no data during a competing live session (paper accounts borrow market
# data from their live user, so a login with either account anywhere triggers it).
_EXPECTED_MDT_ERRORS: frozenset[int] = frozenset({10089, 10090, 10197})

_ib_log = logging.getLogger("ib_async")


_EXPECTED_MDT_PATTERN = re.compile(
    r"\b(" + "|".join(str(c) for c in _EXPECTED_MDT_ERRORS) + r")\b"
)


class _SuppressExpectedMdtWarnings(logging.Filter):
    """Downgrades expected IBKR market-data permission log lines to DEBUG.

    Attached to the ib_async logger only during get_quote(); removed in finally
    so unrelated ib_async warnings are never silenced.
    Uses a word-boundary pattern so a conid like 100890 is not a false match.
    """
    def filter(self, record: logging.LogRecord) -> bool:
        if _EXPECTED_MDT_PATTERN.search(record.getMessage()):
            record.levelno = logging.DEBUG
            record.levelname = "DEBUG"
        return True


def _quote_val(val: object) -> float | None:
    """Map IBKR nan / unset sentinel / None to Python None."""
    if val is None:
        return None
    try:
        f = float(val)  # type: ignore[arg-type]
        return None if (not math.isfinite(f) or abs(f) >= _IBKR_UNSET) else f
    except (TypeError, ValueError):
        return None


def _lmt_price(val: float) -> float | None:
    return val if val and 0 < val < _IBKR_UNSET else None


def _nan_to_none(v: float) -> float | None:
    """ib_async reports unset portfolio/PnL floats as nan — or as IB's
    DBL_MAX sentinel, same as the quote fields _quote_val guards."""
    return None if v is None or math.isnan(v) or abs(v) >= _IBKR_UNSET else v


def _order_stop_price(order: Order) -> float | None:
    return _lmt_price(getattr(order, "auxPrice", None))


def _order_parent_id(order: Order) -> int | None:
    return order.parentId or None


def _order_oca_group(order: Order) -> str | None:
    return order.ocaGroup or None


def _order_ref(order: Order) -> str | None:
    return order.orderRef or None


def _apply_plan_prices(order: Order, plan: "ExecutionPlan") -> None:
    if plan.order_type in ("LMT", "STP LMT") and plan.limit_price is not None:
        order.lmtPrice = plan.limit_price
    if plan.order_type in ("STP", "STP LMT") and plan.stop_price is not None:
        order.auxPrice = plan.stop_price


class TwsBrokerAdapter:
    """Owns the ib_async IB connection. No ib_async types may leak beyond this class."""

    def __init__(self) -> None:
        self._ib = IB()
        self._state: TwsAdapterState = "not_initialized"
        self._client_id: int = 1
        self._last_host: str = "127.0.0.1"
        self._connected_port: int | None = None
        self._kill_switch_active: bool = False
        self._stream_subscriptions: dict[WebSocket, dict[int, set[str]]] = {}
        self._quote_streams: dict[int, dict[str, object]] = {}
        self._bar_streams: dict[tuple[int, str], dict[str, object]] = {}
        self._depth_streams: dict[int, dict[str, object]] = {}
        self._recon_changed_task: asyncio.Task | None = None
        self._pnl_singles: dict[int, PnLSingle] = {}
        self._account_pnl: PnL | None = None
        self._data_semaphore = asyncio.Semaphore(4)
        self._entry_account_lock = asyncio.Lock()
        self._storage = None
        self._storage_tasks: set[asyncio.Task] = set()
        self._storage_error: str | None = None
        self._contract_metadata_cache: dict[int, dict] = {}
        self._reconciling = False

        async def _on_connected(*_args: object) -> None:
            await self._broadcast_stream_status(True)

        async def _on_disconnected(*_args: object) -> None:
            await self._broadcast_stream_status(False)
            self._clear_stream_registry()
            self._pnl_singles.clear()
            self._account_pnl = None
            self._contract_metadata_cache.clear()

        def _on_recon_changed(*_args: object) -> None:
            if self._recon_changed_task is not None and not self._recon_changed_task.done():
                return
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return
            self._recon_changed_task = loop.create_task(self._debounced_recon_broadcast())

        def _on_exec_details(trade: Trade, fill: Fill) -> None:
            self._queue_fill_storage(fill)
            # connectAsync's sync replays today's executions through this same
            # event before _state flips to "connected" — suppress those, or
            # every reconnect toasts the whole day's fills again.
            if self._state != "connected" or self._reconciling:
                return
            side = "BUY" if fill.execution.side == "BOT" else "SELL"
            event = TwsFillEvent(
                conid=fill.contract.conId,
                symbol=fill.contract.symbol,
                side=side,
                quantity=fill.execution.shares,
                price=fill.execution.price,
                order_ref=trade.order.orderRef or None,
            )
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return
            loop.create_task(self._broadcast_fill(event))

        self._stream_connected_handler = _on_connected
        self._stream_disconnected_handler = _on_disconnected
        self._recon_changed_handler = _on_recon_changed
        self._exec_details_handler = _on_exec_details
        self._ib.connectedEvent += self._stream_connected_handler
        self._ib.disconnectedEvent += self._stream_disconnected_handler
        self._ib.orderStatusEvent += self._recon_changed_handler
        self._ib.execDetailsEvent += self._recon_changed_handler
        self._ib.execDetailsEvent += self._exec_details_handler
        self._ib.positionEvent += self._recon_changed_handler
        self._ib.commissionReportEvent += self._on_commission
        # openOrderEvent covers modifies made in the TWS UI itself — those
        # update the order in place without a field-changed orderStatus.
        self._ib.openOrderEvent += self._recon_changed_handler

    async def connect(self, host: str, port: int, client_id: int) -> None:
        # Kept in the signature for old callers; the sidecar owns the ID.
        client_id = 1
        self._state = "connecting"
        self._client_id = client_id
        self._last_host = host
        self._connected_port = None
        self._reconciling = True
        try:
            await self._ib.connectAsync(host, port, clientId=client_id, timeout=10)
            await self._ib.reqPositionsAsync()
            await self._ib.reqAllOpenOrdersAsync()
            self._connected_port = port
            self._state = "connected"
            if self._storage is not None:
                fills = await self._ib.reqExecutionsAsync()
                for fill in fills:
                    self._queue_fill_storage(fill)
                    self._on_commission(None, fill, fill.commissionReport)
                await self.flush_storage()
        except (ConnectionRefusedError, asyncio.TimeoutError, OSError, RuntimeError) as exc:
            # ponytail: covers the known ib_async connect-time exceptions; client-ID
            # conflict arrives as an error callback, not an exception — it surfaces
            # as a dropped connection visible on the next status poll.
            log.warning("TWS connect failed (%s:%s cid=%s): %s", host, port, client_id, exc)
            self._state = "error"
        finally:
            self._reconciling = False

    def _classify_entitlement(
        self, market_data_type_code: int | None, error_code: int | None,
    ) -> tuple[MarketDataType, str | None]:
        """Map IBKR market-data signals to Orbit entitlement state."""
        if error_code == 10089:
            return (
                "unavailable",
                "API market data subscription required; delayed market data may be available.",
            )
        if error_code == 10090:
            return (
                "partial",
                "Partial market data subscription — some fields may be missing.",
            )
        if error_code == 10197:
            return (
                "unavailable",
                "Another IBKR session (TWS, mobile, or web) is holding this account's "
                "market data — log out other sessions to restore data here.",
            )
        return _MDT_MAP.get(market_data_type_code or 0, "unknown"), None

    async def disconnect(self) -> None:
        if self._state == "not_initialized":
            return
        if self._ib.isConnected():
            self._ib.disconnect()
        self._state = "disconnected"

    def is_connected(self) -> bool:
        return self._state == "connected" and self._ib.isConnected()

    def is_paper_port(self) -> bool:
        """Fail-closed paper gate: True only for ports 4002 and 7497."""
        return self._connected_port in PAPER_PORTS

    def is_kill_switch_active(self) -> bool:
        return self._kill_switch_active

    def connected_host(self) -> str:
        return self._last_host

    def connected_port(self) -> int | None:
        return self._connected_port

    def connected_account_id(self) -> str | None:
        if not self.is_connected():
            return None
        accounts = self._ib.managedAccounts()
        return accounts[0] if len(accounts) == 1 else None

    def assert_paper_identity(self) -> str:
        """Use fresh broker identity, not the UI, port alone, or a cached snapshot."""
        if not self.is_connected():
            raise TwsPlaceOrderGuardError("not_connected")
        if not self.is_paper_port():
            raise TwsPlaceOrderGuardError("not_paper_port")
        account = self.connected_account_id()
        if not account or not PAPER_ACCOUNT_PATTERN.fullmatch(account):
            raise TwsPlaceOrderGuardError("not_paper_account")
        return account

    def paper_identity_evidence(self) -> dict:
        """Diagnostic shape only, never account identifiers."""
        connected = self.is_connected()
        accounts = self._ib.managedAccounts() if connected else []
        return {
            "connected": connected, "paper_port": self.is_paper_port(),
            "account_count": len(accounts),
            "matching_du_account_count": sum(bool(PAPER_ACCOUNT_PATTERN.fullmatch(a)) for a in accounts),
            "single_paper_account": len(accounts) == 1 and bool(PAPER_ACCOUNT_PATTERN.fullmatch(accounts[0])),
        }

    def stream_socket_is_open(self, websocket: WebSocket) -> bool:
        return (
            websocket.client_state == WebSocketState.CONNECTED
            and websocket.application_state == WebSocketState.CONNECTED
        )

    def _stream_channel_key(self, req: TwsStreamSubscribeRequest) -> str:
        if req.channel == "bars":
            return f"bars:{req.timeframe or '5m'}"
        return req.channel

    def _stream_has_other_holder(self, websocket: WebSocket, conid: int, channel_key: str) -> bool:
        for other_ws, conids in self._stream_subscriptions.items():
            if other_ws is websocket:
                continue
            if channel_key in conids.get(conid, set()):
                return True
        return False

    def stream_register_socket(self, websocket: WebSocket) -> None:
        self._stream_subscriptions.setdefault(websocket, {})

    async def stream_subscribe(self, websocket: WebSocket, req: TwsStreamSubscribeRequest) -> None:
        conids = self._stream_subscriptions.setdefault(websocket, {})
        channels = conids.setdefault(req.conid, set())
        channels.add(self._stream_channel_key(req))
        if req.channel == "quote":
            await self.subscribe_quote(websocket, req.conid)
        elif req.channel == "bars":
            await self.subscribe_bars(websocket, req.conid, req.timeframe or "5m")
        elif req.channel == "depth":
            await self.subscribe_depth(websocket, req.conid)

    async def stream_unsubscribe(self, websocket: WebSocket, req: TwsStreamSubscribeRequest) -> None:
        channel_key = self._stream_channel_key(req)
        if req.channel == "quote":
            self.unsubscribe_quote(websocket, req.conid)
            return
        if req.channel == "bars":
            self.unsubscribe_bars(websocket, req.conid, req.timeframe or "5m")
            return
        if req.channel == "depth":
            self.unsubscribe_depth(websocket, req.conid)
            return
        self._remove_stream_ownership(websocket, req.conid, channel_key)

    def stream_cleanup(self, websocket: WebSocket) -> None:
        subscriptions = copy.deepcopy(self._stream_subscriptions.get(websocket, {}))
        for conid, channels in subscriptions.items():
            for channel_key in list(channels):
                if channel_key == "quote":
                    self.unsubscribe_quote(websocket, conid)
                elif channel_key.startswith("bars:"):
                    self.unsubscribe_bars(websocket, conid, channel_key.split(":", 1)[1])
                elif channel_key == "depth":
                    self.unsubscribe_depth(websocket, conid)
                else:
                    self._remove_stream_ownership(websocket, conid, channel_key)
        self._stream_subscriptions.pop(websocket, None)

    def _clear_stream_registry(self) -> None:
        for state in self._quote_streams.values():
            state["ticker"].updateEvent -= state["update_handler"]
            self._ib.errorEvent -= state["error_handler"]
        for state in self._bar_streams.values():
            state["bar_data_list"].updateEvent -= state["update_handler"]
        for state in self._depth_streams.values():
            state["ticker"].updateEvent -= state["update_handler"]
            self._ib.errorEvent -= state["error_handler"]
        self._stream_subscriptions = {
            websocket: {}
            for websocket in list(self._stream_subscriptions)
            if self.stream_socket_is_open(websocket)
        }
        self._quote_streams = {}
        self._bar_streams = {}
        self._depth_streams = {}

    def _remove_stream_ownership(self, websocket: WebSocket, conid: int, channel_key: str) -> None:
        conids = self._stream_subscriptions.setdefault(websocket, {})
        channels = conids.get(conid)
        if not channels:
            return
        channels.discard(channel_key)
        if not channels:
            conids.pop(conid, None)
        if not conids:
            self._stream_subscriptions[websocket] = {}

    def _quote_event_payload(
        self, conid: int, ticker: object, captured_errors: list[int],
    ) -> TwsQuoteStreamEvent:
        last = _quote_val(getattr(ticker, "last", None))
        bid = _quote_val(getattr(ticker, "bid", None))
        ask = _quote_val(getattr(ticker, "ask", None))
        bid_size = _quote_val(getattr(ticker, "bidSize", None))
        ask_size = _quote_val(getattr(ticker, "askSize", None))
        high = _quote_val(getattr(ticker, "high", None))
        low = _quote_val(getattr(ticker, "low", None))
        volume = _quote_val(getattr(ticker, "volume", None))
        vals = (last, bid, ask, bid_size, ask_size, high, low, volume)
        if any(v is not None for v in vals):
            entitlement = _MDT_MAP.get(getattr(ticker, "marketDataType", 0) or 0, "unknown")
            return TwsQuoteStreamEvent(
                conid=conid,
                last=last,
                bid=bid,
                ask=ask,
                bid_size=bid_size,
                ask_size=ask_size,
                high=high,
                low=low,
                volume=volume,
                entitlement=entitlement,
                **quote_quality(getattr(ticker, "time", None), entitlement, bid, ask),
            )

        error_code = next((code for code in captured_errors if code in _EXPECTED_MDT_ERRORS), None)
        entitlement, unavailable_reason = self._classify_entitlement(
            getattr(ticker, "marketDataType", None), error_code,
        )
        return TwsQuoteStreamEvent(
            conid=conid,
            last=last,
            bid=bid,
            ask=ask,
            bid_size=bid_size,
            ask_size=ask_size,
            high=high,
            low=low,
            volume=volume,
            entitlement=entitlement if error_code is not None else "unavailable",
            unavailable_reason=unavailable_reason if error_code is not None else "Market data unavailable.",
        )

    async def _broadcast_quote_event(self, conid: int) -> None:
        state = self._quote_streams.get(conid)
        if not state:
            return
        event = self._quote_event_payload(
            conid,
            state["ticker"],
            state["captured_errors"],  # type: ignore[arg-type]
        ).model_dump(mode="json")
        dead: list[WebSocket] = []
        for websocket, conids in list(self._stream_subscriptions.items()):
            if "quote" not in conids.get(conid, set()):
                continue
            if not self.stream_socket_is_open(websocket):
                dead.append(websocket)
                continue
            try:
                await websocket.send_json(event)
            except RuntimeError:
                dead.append(websocket)
        for websocket in dead:
            self.stream_cleanup(websocket)

    async def subscribe_quote(self, websocket: WebSocket, conid: int) -> None:
        state = self._quote_streams.get(conid)
        if state:
            return

        self._ib.reqMarketDataType(4)
        contract = Contract(conId=conid, exchange="SMART", currency="USD", secType="STK")
        ticker = self._ib.reqMktData(contract, snapshot=False)
        captured_errors: list[int] = []

        def _on_error(_req_id: int, code: int, _msg: str, contract_arg: object) -> None:
            if getattr(contract_arg, "conId", None) == conid and code in _EXPECTED_MDT_ERRORS:
                captured_errors.append(code)

        def _on_update(*_args: object) -> None:
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return
            loop.create_task(self._broadcast_quote_event(conid))

        self._ib.errorEvent += _on_error
        ticker.updateEvent += _on_update
        self._quote_streams[conid] = {
            "contract": contract,
            "ticker": ticker,
            "error_handler": _on_error,
            "update_handler": _on_update,
            "captured_errors": captured_errors,
        }

    def unsubscribe_quote(self, websocket: WebSocket, conid: int) -> None:
        self._remove_stream_ownership(websocket, conid, "quote")
        if self._stream_has_other_holder(websocket, conid, "quote"):
            return
        state = self._quote_streams.pop(conid, None)
        if not state:
            return
        ticker = state["ticker"]
        ticker.updateEvent -= state["update_handler"]
        self._ib.errorEvent -= state["error_handler"]
        self._ib.cancelMktData(state["contract"])

    async def _broadcast_bar_event(self, conid: int, timeframe: str) -> None:
        state = self._bar_streams.get((conid, timeframe))
        if not state:
            return
        bar_data_list = state["bar_data_list"]
        if not bar_data_list:
            return
        last = bar_data_list[-1]
        try:
            d = last.date
            if isinstance(d, datetime):
                t = int(d.timestamp())
            elif isinstance(d, date_):
                t = int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp())
            else:
                return
        except (TypeError, ValueError, AttributeError, OverflowError):
            return
        event = TwsBarUpdateEvent(
            conid=conid,
            timeframe=timeframe,
            bar=BarSnapshot(
                time=t, open=last.open, high=last.high, low=last.low,
                close=last.close, volume=last.volume,
            ),
        ).model_dump()
        channel_key = f"bars:{timeframe}"
        dead: list[WebSocket] = []
        for websocket, conids in list(self._stream_subscriptions.items()):
            if channel_key not in conids.get(conid, set()):
                continue
            if not self.stream_socket_is_open(websocket):
                dead.append(websocket)
                continue
            try:
                await websocket.send_json(event)
            except RuntimeError:
                dead.append(websocket)
        for websocket in dead:
            self.stream_cleanup(websocket)

    async def subscribe_bars(self, websocket: WebSocket, conid: int, timeframe: str) -> None:
        key = (conid, timeframe)
        if key in self._bar_streams:
            return

        bar_size, duration = self._TF_MAP[timeframe]  # router/model validates; KeyError here is a bug
        contract = Contract(conId=conid, secType="STK", exchange="SMART", currency="USD")
        try:
            bar_data_list = await self._ib.reqHistoricalDataAsync(
                contract,
                endDateTime="",
                durationStr=duration,
                barSizeSetting=bar_size,
                whatToShow="TRADES",
                useRTH=True,
                formatDate=1,
                keepUpToDate=True,
            )
        except (RuntimeError, OSError, asyncio.TimeoutError) as exc:
            log.warning("Bar stream subscribe failed conid=%s tf=%s: %s", conid, timeframe, exc)
            return

        def _on_bar_update(*_args: object) -> None:
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return
            loop.create_task(self._broadcast_bar_event(conid, timeframe))

        bar_data_list.updateEvent += _on_bar_update
        self._bar_streams[key] = {
            "bar_data_list": bar_data_list,
            "update_handler": _on_bar_update,
        }

    def unsubscribe_bars(self, websocket: WebSocket, conid: int, timeframe: str) -> None:
        channel_key = f"bars:{timeframe}"
        self._remove_stream_ownership(websocket, conid, channel_key)
        if self._stream_has_other_holder(websocket, conid, channel_key):
            return
        state = self._bar_streams.pop((conid, timeframe), None)
        if not state:
            return
        bar_data_list = state["bar_data_list"]
        bar_data_list.updateEvent -= state["update_handler"]
        self._ib.cancelHistoricalData(bar_data_list)

    def _depth_event_payload(
        self, conid: int, ticker: object, error_msg: str | None,
    ) -> TwsDepthUpdateEvent:
        if error_msg is not None:
            return TwsDepthUpdateEvent(
                conid=conid, bids=[], asks=[],
                entitlement="unavailable", unavailable_reason=error_msg,
            )
        bids = [
            TwsDepthLevel(price=level.price, size=level.size, market_maker=level.marketMaker or None)
            for level in getattr(ticker, "domBids", [])
        ]
        asks = [
            TwsDepthLevel(price=level.price, size=level.size, market_maker=level.marketMaker or None)
            for level in getattr(ticker, "domAsks", [])
        ]
        return TwsDepthUpdateEvent(conid=conid, bids=bids, asks=asks, entitlement="live")

    async def _broadcast_depth_event(self, conid: int) -> None:
        state = self._depth_streams.get(conid)
        if not state:
            return
        event = self._depth_event_payload(conid, state["ticker"], state["error_msg"]).model_dump()
        dead: list[WebSocket] = []
        for websocket, conids in list(self._stream_subscriptions.items()):
            if "depth" not in conids.get(conid, set()):
                continue
            if not self.stream_socket_is_open(websocket):
                dead.append(websocket)
                continue
            try:
                await websocket.send_json(event)
            except RuntimeError:
                dead.append(websocket)
        for websocket in dead:
            self.stream_cleanup(websocket)

    async def subscribe_depth(self, websocket: WebSocket, conid: int) -> None:
        if conid in self._depth_streams:
            return

        contract = Contract(conId=conid, exchange="SMART", currency="USD", secType="STK")
        ticker = self._ib.reqMktDepth(contract, numRows=5)

        def _on_error(_req_id: int, code: int, msg: str, contract_arg: object) -> None:
            # Depth failures never surface via marketDataType/10089/10090 — reqMktDepth
            # never raises and an unentitled sub just stays silently empty. The real
            # error (309/2152/10092/etc.) only arrives here, scoped to this conid.
            if getattr(contract_arg, "conId", None) != conid:
                return
            state = self._depth_streams.get(conid)
            if not state:
                return
            state["error_msg"] = msg or f"Depth data unavailable (error {code})."
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return
            loop.create_task(self._broadcast_depth_event(conid))

        def _on_update(*_args: object) -> None:
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return
            loop.create_task(self._broadcast_depth_event(conid))

        self._ib.errorEvent += _on_error
        ticker.updateEvent += _on_update
        self._depth_streams[conid] = {
            "contract": contract,
            "ticker": ticker,
            "error_handler": _on_error,
            "update_handler": _on_update,
            "error_msg": None,
        }

    def unsubscribe_depth(self, websocket: WebSocket, conid: int) -> None:
        self._remove_stream_ownership(websocket, conid, "depth")
        if self._stream_has_other_holder(websocket, conid, "depth"):
            return
        state = self._depth_streams.pop(conid, None)
        if not state:
            return
        ticker = state["ticker"]
        ticker.updateEvent -= state["update_handler"]
        self._ib.errorEvent -= state["error_handler"]
        self._ib.cancelMktDepth(state["contract"])

    async def _broadcast_stream_status(self, connected: bool) -> None:
        event = TwsStreamStatusEvent(connected=connected).model_dump()
        dead: list[WebSocket] = []
        for websocket in list(self._stream_subscriptions):
            if not self.stream_socket_is_open(websocket):
                dead.append(websocket)
                continue
            try:
                await websocket.send_json(event)
            except RuntimeError:
                dead.append(websocket)
        for websocket in dead:
            self.stream_cleanup(websocket)

    async def _debounced_recon_broadcast(self) -> None:
        # ponytail: trailing-edge debounce — a single fill fires orderStatus +
        # execDetails + position events, this coalesces the burst into one push.
        await asyncio.sleep(0.3)
        await self._broadcast_recon_changed()

    async def _broadcast_recon_changed(self) -> None:
        event = TwsReconChangedEvent().model_dump()
        dead: list[WebSocket] = []
        for websocket in list(self._stream_subscriptions):
            if not self.stream_socket_is_open(websocket):
                dead.append(websocket)
                continue
            try:
                await websocket.send_json(event)
            except RuntimeError:
                dead.append(websocket)
        for websocket in dead:
            self.stream_cleanup(websocket)

    async def _broadcast_fill(self, event: TwsFillEvent) -> None:
        payload = event.model_dump()
        dead: list[WebSocket] = []
        for websocket in list(self._stream_subscriptions):
            if not self.stream_socket_is_open(websocket):
                dead.append(websocket)
                continue
            try:
                await websocket.send_json(payload)
            except RuntimeError:
                dead.append(websocket)
        for websocket in dead:
            self.stream_cleanup(websocket)

    async def check_api_server(self) -> bool:
        """Return True if the TWS / IB Gateway API socket is TCP-reachable.

        Short-circuits to True when Orbit's adapter is already connected.
        Otherwise probes the last-used host (default 127.0.0.1) on IB Gateway
        paper port 4002 and TWS paper port 7497 with a 0.5 s timeout each.
        No IB API handshake is performed — just a raw TCP connect/close.
        """
        if self.is_connected():
            return True
        for port in (4002, 7497):
            try:
                _, writer = await asyncio.wait_for(
                    asyncio.open_connection(self._last_host, port), timeout=0.5
                )
                writer.close()
                await writer.wait_closed()
                return True
            except (OSError, asyncio.TimeoutError):
                continue
        return False

    def get_status(self, mode: BrokerSessionMode, api_server_available: bool = False) -> TwsStatusResponse:
        connected = self._state == "connected" and self._ib.isConnected()
        if connected:
            trades = self._ib.openTrades()
            summary = ReconciliationSummary(
                position_count=len(self._ib.positions()),
                open_order_count=len(trades),
                unmanaged_order_count=sum(1 for t in trades if t.order.clientId != self._client_id),
            )
            if self._account_pnl is None:
                accounts = self._ib.managedAccounts()
                if accounts:
                    self._account_pnl = self._ib.reqPnL(accounts[0], "")
        else:
            summary = ReconciliationSummary()
        return TwsStatusResponse(
            mode=mode,
            connected=connected,
            adapter_state=self._state,
            kill_switch_active=self._kill_switch_active,
            reconciliation_summary=summary,
            api_server_available=api_server_available,
            day_pnl=_nan_to_none(self._account_pnl.dailyPnL) if self._account_pnl else None,
        )

    async def get_sec_type(self, conid: int) -> str | None:
        """Returns IBKR secType for a conid, or None if not connected or not found.

        Calls ib_async directly rather than routing through InstrumentIdentityService,
        which is a Client Portal / SQLite cache pattern and does not apply in TWS mode.
        This is the correct routing for TWS-context instrument lookup (approved decision).
        """
        if not self._ib.isConnected():
            return None
        try:
            details = await self._ib.reqContractDetailsAsync(Contract(conId=conid))
        except (RuntimeError, OSError) as exc:
            log.warning("Contract lookup failed for conid %s: %s", conid, exc)
            return None
        return details[0].contract.secType if details else None

    async def search_instruments(self, symbol: str) -> list[InstrumentResult]:
        """Lookup contracts by symbol.

        Tries STK/SMART/USD first; falls back to unconstrained symbol search.
        Returns results sorted with STK SMART USD first.
        Read-only — no orders, no account data, no connections beyond contract details.
        """
        if not self._ib.isConnected():
            return []
        try:
            details = await self._ib.reqContractDetailsAsync(
                Contract(symbol=symbol, secType="STK", exchange="SMART", currency="USD")
            )
            if not details:
                details = await self._ib.reqContractDetailsAsync(Contract(symbol=symbol))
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

    async def get_quote(self, conid: int, *, contract_info: dict | None = None) -> QuoteSnapshot:
        """Fetch a best-effort market data snapshot for a conid.

        Requests delayed-frozen data first so closed-market snapshots are
        available even when live bid/ask is absent. Classifies the response
        by IBKR market data type and surfaces error 10089 as a structured
        unavailable result rather than an indistinguishable all-null snapshot.

        Read-only — no streaming subscription persists after this call.
        """
        if not self._ib.isConnected():
            return QuoteSnapshot()

        captured_errors: list[int] = []

        def _on_error(req_id: int, code: int, msg: str, contract: object) -> None:
            if getattr(contract, "conId", None) == conid:
                captured_errors.append(code)

        _mdt_filter = _SuppressExpectedMdtWarnings()
        self._ib.errorEvent += _on_error
        _ib_log.addFilter(_mdt_filter)
        try:
            # IBKR requires exchange identity for market data (Warning 321).
            # Supplying SMART/STK/USD is enough for equities — IBKR routes SMART
            # to the correct primary exchange for the given conid.
            info = contract_info or {}
            sec_type = info.get("secType", "STK")
            contract = Contract(
                conId=conid, secType=sec_type,
                exchange="SMART" if sec_type in ("STK", "OPT") else info.get("exchange", ""),
                currency=info.get("currency", "USD"),
            )
            # Delayed-frozen first so closed-market snapshots are available
            # even without a live subscription, then live, then delayed.
            # Options never answer a delayed-frozen snapshot (the request just
            # times out), so fall through the types until one returns values.
            tickers = None
            cancelled = True
            for mdt_code in (4, 1, 3):
                self._ib.reqMarketDataType(mdt_code)
                try:
                    attempt = await asyncio.wait_for(
                        self._ib.reqTickersAsync(contract), timeout=5.0
                    )
                except (RuntimeError, OSError, asyncio.TimeoutError) as exc:
                    log.warning("Quote fetch failed for conid %s (type %s): %r", conid, mdt_code, exc)
                    continue
                if not attempt:
                    continue
                tickers = attempt
                cancelled = False
                if any(_quote_val(getattr(attempt[0], field, None)) is not None
                       for field in ("last", "close", "bid", "ask")):
                    break
                # Nothing under this data type — release the subscription and
                # try the next one.
                self._ib.cancelMktData(attempt[0].contract)
                cancelled = True
            if not tickers:
                return QuoteSnapshot()

            t = tickers[0]
            # Cancel the subscription immediately — we only wanted a snapshot.
            if not cancelled:
                self._ib.cancelMktData(t.contract)

            vals = (
                _quote_val(t.last), _quote_val(t.close), _quote_val(t.open),
                _quote_val(t.high), _quote_val(t.low), _quote_val(t.bid), _quote_val(t.ask),
            )
            # Check data before errors: reqMarketDataType(4) causes IBKR to fire
            # 10089 as an informational warning and then still return delayed data.
            # If the ticker has values, return them regardless of the warning.
            if any(v is not None for v in vals):
                # ponytail: marketDataType may be 0 even when delayed values arrive,
                # giving market_data_type="unknown" and "-" in Session Health while
                # prices are visible. Display-only inconsistency; fix if ib_async
                # reliably populates the field in practice.
                mdt = _MDT_MAP.get(getattr(t, "marketDataType", 0) or 0, "unknown")
                model = getattr(t, "modelGreeks", None)
                return QuoteSnapshot(
                    last=vals[0], close=vals[1], open=vals[2], high=vals[3],
                    low=vals[4], bid=vals[5], ask=vals[6],
                    market_data_type=mdt,
                    is_delayed=mdt in ("delayed", "delayed_frozen"),
                    **quote_quality(getattr(t, "time", None), mdt, vals[5], vals[6]),
                    bid_size=_quote_val(getattr(t, "bidSize", None)),
                    ask_size=_quote_val(getattr(t, "askSize", None)),
                    volume=_quote_val(getattr(t, "volume", None)),
                    greeks={key: _quote_val(getattr(model, key, None))
                            for key in ("delta", "gamma", "theta", "vega", "impliedVol")}
                    if model is not None else None,
                )

            error_code = next((code for code in captured_errors if code in _EXPECTED_MDT_ERRORS), None)
            market_data_type, unavailable_reason = self._classify_entitlement(
                getattr(t, "marketDataType", None),
                error_code,
            )
            if error_code is not None:
                return QuoteSnapshot(
                    market_data_type=market_data_type,
                    is_delayed=False,
                    error_code=error_code,
                    unavailable_reason=unavailable_reason,
                )

            return QuoteSnapshot(
                market_data_type="unavailable",
                unavailable_reason="Market data unavailable.",
            )
        finally:
            self._ib.errorEvent -= _on_error
            _ib_log.removeFilter(_mdt_filter)

    def get_reconciliation(self) -> ReconciliationSnapshot:
        if not self._ib.isConnected():
            return ReconciliationSnapshot()

        raw_positions = self._ib.positions()
        held_conids = {p.contract.conId for p in raw_positions}
        portfolio_by_conid = {item.contract.conId: item for item in self._ib.portfolio()}

        # Daily P&L: lazy sync-on-recon against reqPnLSingle subscriptions, no
        # dedicated event lifecycle. First read after subscribing is None until
        # the ~1s-later async update lands; the next recon fills it in.
        # ponytail: keyed by conid only — a conid held in two managed accounts
        # collapses to one row/subscription. Single-account logins are the
        # supported case; portfolio() enrichment and the day-P&L strip likewise
        # cover the default account only.
        account_by_conid = {p.contract.conId: p.account for p in raw_positions}
        for conid in held_conids - self._pnl_singles.keys():
            self._pnl_singles[conid] = self._ib.reqPnLSingle(account_by_conid[conid], "", conid)
        for conid in self._pnl_singles.keys() - held_conids:
            stale = self._pnl_singles.pop(conid)
            self._ib.cancelPnLSingle(stale.account, "", conid)

        positions = []
        for p in raw_positions:
            conid = p.contract.conId
            item = portfolio_by_conid.get(conid)
            pnl_single = self._pnl_singles.get(conid)
            positions.append(
                PositionSnapshot(
                    conid=conid,
                    symbol=p.contract.symbol,
                    position=p.position,
                    avg_cost=p.avgCost,
                    market_price=_nan_to_none(item.marketPrice) if item else None,
                    market_value=_nan_to_none(item.marketValue) if item else None,
                    unrealized_pnl=_nan_to_none(item.unrealizedPNL) if item else None,
                    realized_pnl=_nan_to_none(item.realizedPNL) if item else None,
                    daily_pnl=_nan_to_none(pnl_single.dailyPnL) if pnl_single else None,
                    account=p.account,
                    currency=p.contract.currency or None,
                    sec_type=p.contract.secType or None,
                    multiplier=p.contract.multiplier or None,
                    strike=p.contract.strike if p.contract.secType in ("OPT", "FOP") else None,
                    right=p.contract.right or None,
                    expiry=p.contract.lastTradeDateOrContractMonth or None,
                )
            )

        open_orders = [
            OrderSnapshot(
                order_id=t.order.orderId,
                conid=t.contract.conId,
                symbol=t.contract.symbol or t.contract.localSymbol or str(t.contract.conId),
                side=t.order.action,
                quantity=float(t.order.totalQuantity),
                order_type=t.order.orderType,
                lmt_price=_lmt_price(t.order.lmtPrice),
                stop_price=_order_stop_price(t.order),
                status=t.orderStatus.status,
                is_unmanaged=t.order.clientId != self._client_id,
                parent_id=_order_parent_id(t.order),
                oca_group=_order_oca_group(t.order),
                order_ref=_order_ref(t.order),
            )
            for t in self._ib.openTrades()
        ]

        return ReconciliationSnapshot(
            position_count=len(positions),
            open_order_count=len(open_orders),
            unmanaged_order_count=sum(1 for o in open_orders if o.is_unmanaged),
            positions=positions,
            open_orders=open_orders,
            package_warnings=derive_package_warnings(open_orders, positions),
        )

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
        self._ensure_order_mutation_allowed(mode=mode, live_policy=live_policy)
        if plan.status != "valid":
            raise TwsPlaceOrderGuardError("plan_not_valid")

        contract = Contract(conId=plan.conid, symbol=plan.symbol, secType="STK", exchange="SMART", currency="USD")
        order = Order(
            account=self.assert_paper_identity(),
            orderRef=f"ORBIT:TWS:{plan.plan_id}:entry",
            action=plan.side,
            orderType=plan.order_type,
            totalQuantity=plan.quantity,
            tif="DAY",
        )
        _apply_plan_prices(order, plan)
        if advanced_override:
            order.advancedErrorOverride = ",".join(advanced_override)

        trade = self._ib.placeOrder(contract, order)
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
        return await self.place_order(plan, mode="paper", advanced_override=advanced_override)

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
        self._ensure_order_mutation_allowed(mode=mode, live_policy=live_policy)

        contract = Contract(
            conId=preview.conid, symbol=preview.symbol, secType="STK", exchange="SMART", currency="USD"
        )
        order_ids = [self._ib.client.getReqId() for _ in preview.legs]
        order_id_by_role = {leg.role: order_ids[i] for i, leg in enumerate(preview.legs)}

        trades = []
        for i, leg in enumerate(preview.legs):
            order = Order(
                account=self.assert_paper_identity(),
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

            trade = self._ib.placeOrder(contract, order)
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

    def _ensure_order_mutation_allowed(
        self, *, mode: str, live_policy: object | None = None, reducing: bool = False,
    ) -> None:
        """Phase 0 is paper-only even when an internal caller requests live mode."""
        if mode != "paper":
            raise TwsPlaceOrderGuardError("live_trading_disabled")
        self.assert_paper_identity()
        if self._storage_error is not None and not reducing:
            raise TwsPlaceOrderGuardError("broker_log_unavailable")
        if self._kill_switch_active and not reducing:
            raise TwsPlaceOrderGuardError("kill_switch_active")

    def _open_trade_by_order_id(self, order_id: int):  # type: ignore[return]
        for trade in self._ib.openTrades():
            if trade.order.orderId == order_id:
                return trade
        return None

    def _require_data_connection(self) -> None:
        if not self.is_connected():
            raise IBKRConnectionError("TWS / IB Gateway is disconnected")

    @staticmethod
    async def _await_data(operation):
        try:
            return await asyncio.wait_for(operation, 15)
        except (OSError, RuntimeError, TimeoutError) as exc:
            raise IBKRConnectionError("TWS data request failed or timed out") from exc

    def attach_storage(self, db) -> None:
        self._storage = db

    def _queue_storage(self, operation) -> None:
        task = asyncio.create_task(operation)
        self._storage_tasks.add(task)
        def finished(done):
            self._storage_tasks.discard(done)
            if not done.cancelled() and done.exception() is not None:
                self._storage_error = "Broker log persistence failed; reconciliation is required."
                log.error("Broker log persistence failed")
        task.add_done_callback(finished)

    def _queue_fill_storage(self, fill) -> None:
        if self._storage is None or not fill.execution.execId:
            return
        execution, contract = fill.execution, fill.contract
        time = execution.time
        payload = {
            "execution_id": execution.execId, "account": execution.acctNumber,
            "conid": contract.conId, "symbol": contract.symbol,
            "sec_type": contract.secType, "currency": contract.currency,
            "multiplier": contract.multiplier or None,
            "strike": contract.strike if contract.secType in ("OPT", "FOP") else None,
            "right": contract.right or None, "expiry": contract.lastTradeDateOrContractMonth or None,
            "quantity": str(execution.shares), "price": str(execution.price),
            "side": execution.side, "order_id": execution.orderId, "perm_id": execution.permId,
            "order_ref": execution.orderRef or None,
            "executed_at": time.astimezone(timezone.utc).isoformat()
            if time is not None and time.tzinfo is not None else None,
        }
        self._queue_storage(self._storage.record_broker_execution(execution.execId, payload))

    def _on_commission(self, trade, fill, report) -> None:
        if self._storage is None or not report.execId:
            return
        commission = _quote_val(report.commission)
        self._queue_storage(self._storage.record_broker_commission(report.execId, {
            "amount": str(commission) if commission is not None else None,
            "currency": report.currency or None,
            "realized_pnl": _quote_val(report.realizedPNL),
        }))

    async def flush_storage(self) -> None:
        if self._storage_tasks:
            await asyncio.gather(*list(self._storage_tasks), return_exceptions=True)

    async def entry_account_snapshot(self) -> dict:
        """Fresh observed margin fields for entry preflight, with no cached fallback."""
        account = self.assert_paper_identity()
        async with self._entry_account_lock:
            values = {}
            def observed(row):
                if row.account == account and row.tag in {"BuyingPower", "AvailableFunds", "TotalCashValue", "NetLiquidation"}:
                    values[row.tag] = {"value": row.value, "currency": row.currency or None}
            request_id = self._ib.client.getReqId()
            future = self._ib.wrapper.startReq(request_id)
            self._ib.accountSummaryEvent += observed
            try:
                self._ib.client.reqAccountSummary(request_id, "All", "BuyingPower,AvailableFunds,TotalCashValue,NetLiquidation")
                await self._await_data(future)
                if self.assert_paper_identity() != account:
                    raise TwsPlaceOrderGuardError("account_changed")
                return {"summary": values, "summary_freshness": "fresh" if values else "unknown",
                        "received_at": datetime.now(timezone.utc).isoformat()}
            finally:
                self._ib.accountSummaryEvent -= observed
                try:
                    self._ib.client.cancelAccountSummary(request_id)
                finally:
                    self._ib.wrapper._endReq(request_id)

    async def data_account(self) -> dict:
        self._require_data_connection()
        account = self.connected_account_id()
        if account is None:
            raise IBKRRequestError(422, "Exactly one account is required")
        summary = await self._await_data(self._ib.accountSummaryAsync(account))
        tags = {row.tag: {"value": row.value, "currency": row.currency or None}
                for row in summary if row.account == account}
        return {
            "account": account, "source": "tws", "summary": tags,
            # D55: FINRA retired day-trade counting and the $25,000 PDT minimum
            # effective 2026-06-04 (Rule 4210 amendment, Notice 26-10). There is
            # no count left to gate on; intraday risk is governed by Orbit's own
            # guardrails and the broker's real-time intraday margin checks.
            "day_trade_rule": {
                "status": "retired",
                "reference": "FINRA Rule 4210 intraday margin standards "
                             "(Regulatory Notice 26-10, effective 2026-06-04)",
                "legacy_day_trades_remaining": tags.get("DayTradesRemaining"),
            },
            "summary_freshness": "unknown",
            "received_at": datetime.now(timezone.utc).isoformat(),
            "persistence_error": self._storage_error,
        }


    async def option_parameters(self, underlying_conid: int) -> list[dict]:
        metadata = await self.contract_metadata(underlying_conid)
        chains = await self._await_data(self._ib.reqSecDefOptParamsAsync(
            metadata["symbol"], "", metadata["secType"], underlying_conid
        ))
        return [
            {"exchange": chain.exchange, "trading_class": chain.tradingClass,
             "multiplier": chain.multiplier, "expirations": sorted(chain.expirations),
             "strikes": sorted(chain.strikes)}
            for chain in chains if chain.exchange == "SMART" and chain.multiplier == "100"
        ]

    async def option_contracts(
        self, underlying_conid: int, expiration: str, strike: float, right: str
    ) -> list[dict]:
        metadata = await self.contract_metadata(underlying_conid)
        chains = await self.option_parameters(underlying_conid)
        candidates = [c for c in chains if expiration in c["expirations"] and strike in c["strikes"]]
        if len(candidates) != 1:
            raise IBKRRequestError(422, "Option chain unavailable or ambiguous")
        chain = candidates[0]
        details = await self._await_data(self._ib.reqContractDetailsAsync(Contract(
            symbol=metadata["symbol"], secType="OPT", exchange="SMART", currency="USD",
            lastTradeDateOrContractMonth=expiration, strike=strike, right=right,
            multiplier=chain["multiplier"], tradingClass=chain["trading_class"],
        )))
        return [
            self._contract_metadata(d) for d in details
            if d.contract.secType == "OPT" and d.contract.currency == "USD"
            and d.contract.right == right and d.contract.strike == strike
            and d.contract.lastTradeDateOrContractMonth[:8] == expiration
            and d.contract.multiplier == "100"
        ]

    @staticmethod
    def _contract_metadata(detail: object) -> dict:
        contract = detail.contract
        industry = getattr(detail, "industry", "") or ""
        category = getattr(detail, "category", "") or ""
        subcategory = getattr(detail, "subcategory", "") or ""
        sector_text = f"{industry} {category} {subcategory}".lower()
        sector_etf = None
        for words, etf in (
            (("semiconductor",), "SMH"),
            (("technology", "software", "computer"), "XLK"),
            (("financial", "bank", "insurance"), "XLF"),
            (("health", "pharma", "biotech"), "XLV"),
            (("energy", "oil", "gas"), "XLE"),
            (("utilities",), "XLU"),
            (("real estate", "reit"), "XLRE"),
            (("communication", "telecom"), "XLC"),
            (("consumer cyclical", "consumer discretionary"), "XLY"),
            (("consumer defensive", "consumer staples"), "XLP"),
            (("industrial",), "XLI"),
            (("basic material", "materials"), "XLB"),
        ):
            if any(re.search(r"\b" + re.escape(word), sector_text) for word in words):
                sector_etf = etf
                break
        return {
            "source": "tws", "conid": contract.conId,
            "symbol": contract.symbol, "ticker": contract.symbol,
            "companyHeader": getattr(detail, "longName", "") or contract.symbol,
            "secType": contract.secType, "assetClass": contract.secType,
            "currency": contract.currency,
            "listingExchange": contract.primaryExchange or contract.exchange,
            "exchange": contract.exchange,
            "industry": industry or None, "category": category or None,
            "subcategory": subcategory or None, "sector_etf": sector_etf,
            "sector_etf_source": "ibkr" if sector_etf else None,
            "sector_mapping_status": "mapped" if sector_etf else "unknown",
            "multiplier": contract.multiplier or None,
            "strike": contract.strike if contract.secType in ("OPT", "FOP") else None,
            "right": contract.right or None,
            "expiry": contract.lastTradeDateOrContractMonth or None,
            "min_tick": getattr(detail, "minTick", None),
        }

    async def contract_metadata(self, conid: int) -> dict:
        self._require_data_connection()
        if conid in self._contract_metadata_cache:
            metadata = dict(self._contract_metadata_cache[conid])
        else:
            async with self._data_semaphore:
                details = await self._await_data(
                    self._ib.reqContractDetailsAsync(Contract(conId=conid))
                )
            exact = [item for item in details if item.contract.conId == conid]
            if len(exact) != 1:
                raise IBKRRequestError(422, "Contract identity is missing or ambiguous")
            self._contract_metadata_cache[conid] = self._contract_metadata(exact[0])
            metadata = dict(self._contract_metadata_cache[conid])
        # D57: an owner override wins over IBKR's own category mapping (e.g.
        # IREN belongs to WGMI, not the XLF IBKR derives from its category).
        override = (await self._sector_etf_overrides()).get(str(metadata.get("symbol") or "").upper())
        if override:
            metadata["sector_etf"] = override
            metadata["sector_etf_source"] = "override"
            metadata["sector_mapping_status"] = "override"
        return metadata

    async def _sector_etf_overrides(self) -> dict[str, str]:
        """Owner sector-ETF overrides from settings (D57). Read on every call:
        a local SQLite lookup is cheap and changes must take effect at once."""
        if self._storage is None:
            return {}
        raw = await self._storage.get_setting("orbit.sector_etf_overrides")
        if not raw:
            return {}
        try:
            data = json.loads(raw)
        except ValueError:
            log.warning("Ignoring invalid orbit.sector_etf_overrides setting")
            return {}
        if not isinstance(data, dict):
            return {}
        overrides = {}
        for key, value in data.items():
            symbol, etf = str(key).strip().upper(), str(value).strip().upper()
            if re.fullmatch(r"[A-Z][A-Z.]{0,9}", symbol) and re.fullmatch(r"[A-Z][A-Z.]{0,9}", etf):
                overrides[symbol] = etf
            else:
                log.warning("Ignoring invalid sector-ETF override %r -> %r", key, value)
        return overrides

    async def search_contract_metadata(self, symbol: str, sec_type: str = "") -> list[dict]:
        self._require_data_connection()
        async with self._data_semaphore:
            descriptions = await self._await_data(self._ib.reqMatchingSymbolsAsync(symbol))
        if descriptions is None:
            # ib_async returns None on its own timeout; that is not "no match".
            raise IBKRConnectionError("TWS symbol search timed out")
        candidates = [
            d.contract for d in descriptions or []
            if not sec_type or d.contract.secType == sec_type
        ][:20]
        results = await asyncio.gather(
            *(self.contract_metadata(c.conId) for c in candidates)
        )
        return results

    async def historical_data(
        self, conid: int, *, duration: str, bar_size: str
    ) -> dict:
        self._require_data_connection()
        metadata = await self.contract_metadata(conid)
        contract = Contract(
            conId=conid, secType=metadata["secType"], currency=metadata["currency"],
            exchange="SMART" if metadata["secType"] in ("STK", "OPT") else metadata["exchange"],
        )
        earliest = await self._earliest_data_at(contract)
        async with self._data_semaphore:
            raw = await self._ib.reqHistoricalDataAsync(
                contract, endDateTime="", durationStr=duration,
                barSizeSetting=bar_size, whatToShow="TRADES", useRTH=True,
                formatDate=2, keepUpToDate=False, timeout=30,
            )

        bars = []
        for bar in raw:
            value = bar.date
            if isinstance(value, datetime):
                if value.tzinfo is None:
                    raise IBKRRequestError(422, "Historical timestamp lacks timezone")
                timestamp = int(value.timestamp())
            elif isinstance(value, date_):
                timestamp = int(datetime(value.year, value.month, value.day, tzinfo=timezone.utc).timestamp())
            else:
                raise IBKRRequestError(422, "Historical timestamp is unavailable")
            bars.append({"t": timestamp * 1000, "o": bar.open, "h": bar.high,
                         "l": bar.low, "c": bar.close, "v": bar.volume})
        # D56: an all-time high is claimed only when this window reaches IBKR's
        # earliest available data. Compared at day granularity because daily and
        # larger bars are stamped at day boundaries in differing timezones.
        window_high = max((b["h"] for b in bars), default=None)
        earliest_at = int(earliest.timestamp() * 1000) if earliest is not None else None
        ath, ath_status, reason = None, "unknown", None
        if not bars or window_high is None:
            reason = "No bars returned for the requested window."
        elif earliest is None:
            reason = "IBKR's earliest-data timestamp is unavailable; coverage is unverified."
        else:
            first_day = datetime.fromtimestamp(bars[0]["t"] / 1000, tz=timezone.utc).date()
            if first_day <= earliest.astimezone(timezone.utc).date():
                ath, ath_status = window_high, "verified"
            else:
                ath_status = "partial"
                reason = (
                    "Window starts after IBKR's earliest available data "
                    f"({earliest.astimezone(timezone.utc).date().isoformat()}); "
                    "earlier highs may exist."
                )
        return {
            "data": bars, "source": "tws", "outside_rth": False,
            "coverage": {
                "requested_duration": duration, "bar_size": bar_size, "bars": len(bars),
                "first_bar_at": bars[0]["t"] if bars else None,
                "last_bar_at": bars[-1]["t"] if bars else None,
                "earliest_data_at": earliest_at,
                "window_high": window_high,
                "ath": ath, "ath_status": ath_status,
                "reason": reason,
            },
        }

    async def _earliest_data_at(self, contract: Contract) -> datetime | None:
        """IBKR's earliest available TRADES data for a contract (reqHeadTimeStamp).

        Failures degrade coverage to "unknown" rather than failing the history
        request itself.
        """
        try:
            async with self._data_semaphore:
                head = await self._await_data(self._ib.reqHeadTimeStampAsync(
                    contract, whatToShow="TRADES", useRTH=True, formatDate=2,
                ))
        except (IBKRError, ConnectionError, asyncio.TimeoutError, OSError, RuntimeError) as exc:
            log.warning("reqHeadTimeStamp failed for conId=%s: %s", contract.conId, exc)
            return None
        if not isinstance(head, datetime):
            return None
        return head if head.tzinfo is not None else head.replace(tzinfo=timezone.utc)


    async def refresh_open_orders(self) -> None:
        self._require_data_connection()
        await self._await_data(self._ib.reqOpenOrdersAsync())

    async def submit_engine_package(
        self, *, conid: int, metadata: dict, legs: list[dict],
    ) -> list[dict]:
        """Submit a Phase 5 paper engine package (parent-linked stock brackets or single-leg long option)."""
        self._ensure_order_mutation_allowed(mode="paper")
        account = self.assert_paper_identity()
        if not legs:
            raise TwsPlaceOrderGuardError("empty_order_package")

        sec_type = metadata.get("secType")
        if sec_type not in {"STK", "OPT"} or metadata.get("currency") != "USD":
            raise TwsPlaceOrderGuardError("unsupported_instrument")
        if sec_type == "OPT":
            if (
                len(legs) != 1
                or legs[0].get("action") != "BUY"
                or legs[0].get("order_type") != "LMT"
                or legs[0].get("parent_role") is not None
                or legs[0].get("time_condition") is not None
            ):
                raise TwsPlaceOrderGuardError("option_brackets_unsupported")
            contract = Contract(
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
        else:
            contract = Contract(
                conId=conid,
                symbol=str(metadata.get("symbol") or ""),
                secType="STK",
                exchange="SMART",
                currency="USD",
            )

        order_ids = [self._ib.client.getReqId() for _ in legs]
        order_id_by_role = {leg["role"]: order_ids[i] for i, leg in enumerate(legs)}
        eastern = ZoneInfo("America/New_York")
        trades: list[tuple[dict, Trade]] = []
        sent_refs: list[str] = []

        for i, leg in enumerate(legs):
            order = Order(
                account=account,
                orderId=order_ids[i],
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

            try:
                trade = self._ib.placeOrder(contract, order)
            except (OSError, RuntimeError, ValueError) as exc:
                raise EngineSubmissionInterruptedError(
                    "Broker submission was interrupted. Reconnect and reconcile before retrying.",
                    sent_refs=[*sent_refs, leg["order_ref"]],
                ) from exc
            sent_refs.append(leg["order_ref"])
            trades.append((leg, trade))

        for _, trade in trades:
            if getattr(trade, "advancedError", ""):
                raise EngineSubmissionInterruptedError(
                    f"Broker returned an advanced reject after submission: {trade.advancedError}",
                    sent_refs=sent_refs,
                )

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
        self._ensure_order_mutation_allowed(mode="paper", reducing=True)
        trade = self._open_trade_by_order_id(order_id)
        if trade is None:
            raise TwsPlaceOrderGuardError("order_not_found")
        if trade.order.account and trade.order.account != self.assert_paper_identity():
            raise TwsPlaceOrderGuardError("not_paper_account")
        if trade.order.orderRef != expected_order_ref:
            raise TwsPlaceOrderGuardError("order_ref_mismatch")
        self._ib.cancelOrder(trade.order)
        return {
            "order_id": order_id,
            "order_ref": expected_order_ref,
            "status": trade.orderStatus.status or "cancel_requested",
        }

    def modify_engine_stop(
        self, order_id: int, *, expected_order_ref: str, new_stop: float, reducing: bool,
    ) -> dict:
        """Modify a proven parent-linked protective stop in place (same orderId, never cancel-and-replace)."""
        self._ensure_order_mutation_allowed(mode="paper", reducing=reducing)
        trade = self._open_trade_by_order_id(order_id)
        if trade is None:
            raise TwsPlaceOrderGuardError("order_not_found")
        account = self.assert_paper_identity()
        if trade.order.account and trade.order.account != account:
            raise TwsPlaceOrderGuardError("not_paper_account")
        if trade.order.orderRef != expected_order_ref:
            raise TwsPlaceOrderGuardError("order_ref_mismatch")
        if trade.order.orderType != "STP" or trade.order.action != "SELL":
            raise TwsPlaceOrderGuardError("unsupported_stop_order")
        # Phase 2 paper evidence: parent-linked bracket stops accept same-ID modification
        # when explicit OCA fields are omitted; standalone explicit-OCA orders return error 10326.
        if not getattr(trade.order, "parentId", 0) and getattr(trade.order, "ocaGroup", ""):
            raise TwsPlaceOrderGuardError("oca_group_modify_unsupported")
        trade.order.auxPrice = float(new_stop)
        if getattr(trade.order, "parentId", 0):
            trade.order.ocaGroup = ""
            trade.order.ocaType = 0
        trade.order.account = account
        trade.advancedError = ""
        result = self._ib.placeOrder(trade.contract, trade.order)
        return {
            "order_id": order_id,
            "order_ref": expected_order_ref,
            "stop_price": float(new_stop),
            "status": result.orderStatus.status or "modify_requested",
        }

    async def exit_engine_position(
        self, *, conid: int, metadata: dict, quantity: float, order_ref: str, cancel_order_ids: list[int],
    ) -> dict:
        """Risk-reducing market exit for an Orbit trade: cancel only its own working orders, then SELL MKT."""
        self._ensure_order_mutation_allowed(mode="paper", reducing=True)
        account = self.assert_paper_identity()
        canceled = []
        for oid in cancel_order_ids:
            trade = self._open_trade_by_order_id(oid)
            if trade is None:
                continue
            if trade.order.account and trade.order.account != account:
                raise TwsPlaceOrderGuardError("not_paper_account")
            self._ib.cancelOrder(trade.order)
            canceled.append(oid)
        sec_type = metadata.get("secType") or "STK"
        if sec_type == "OPT":
            contract = Contract(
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
        else:
            contract = Contract(
                conId=conid,
                symbol=str(metadata.get("symbol") or ""),
                secType="STK",
                exchange="SMART",
                currency="USD",
            )
        order = Order(
            account=account,
            orderId=self._ib.client.getReqId(),
            action="SELL",
            orderType="MKT",
            totalQuantity=float(quantity),
            tif="DAY",
            transmit=True,
            outsideRth=False,
            orderRef=order_ref,
        )
        trade = self._ib.placeOrder(contract, order)
        return {
            "order_id": trade.order.orderId,
            "order_ref": order_ref,
            "quantity": float(quantity),
            "canceled_order_ids": canceled,
            "status": trade.orderStatus.status or "sent_to_tws",
        }

    def protect_holding_stop(self, *, conid: int, metadata: dict, quantity: float, stop_price: float) -> dict:
        """Risk-reducing GTC protective stop for an unprotected stock holding (never options)."""
        self._ensure_order_mutation_allowed(mode="paper", reducing=True)
        account = self.assert_paper_identity()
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
            orderId=self._ib.client.getReqId(),
            action="SELL",
            orderType="STP",
            auxPrice=float(stop_price),
            totalQuantity=float(quantity),
            tif="GTC",
            transmit=True,
            outsideRth=False,
            orderRef=order_ref,
        )
        trade = self._ib.placeOrder(contract, order)
        return {
            "order_id": trade.order.orderId,
            "order_ref": order_ref,
            "stop_price": float(stop_price),
            "quantity": float(quantity),
            "status": trade.orderStatus.status or "sent_to_tws",
        }

    def cancel_working_order(self, order_id: int, *, reducing: bool) -> dict:
        """Cancel a non-Orbit working order; removing a protective stop requires reducing=False."""
        self._ensure_order_mutation_allowed(mode="paper", reducing=reducing)
        trade = self._open_trade_by_order_id(order_id)
        if trade is None:
            raise TwsPlaceOrderGuardError("order_not_found")
        if trade.order.account and trade.order.account != self.assert_paper_identity():
            raise TwsPlaceOrderGuardError("not_paper_account")
        self._ib.cancelOrder(trade.order)
        return {
            "order_id": order_id,
            "status": trade.orderStatus.status or "cancel_requested",
        }

    def cancel_order(self, order_id: int, *, mode: str = "paper", live_policy: object | None = None) -> TwsOrderActionResult:
        # A generic cancel may remove protection. Phase 2 will classify it by
        # leg role; do not bypass the existing lock for an unknown order here.
        self._ensure_order_mutation_allowed(mode=mode, live_policy=live_policy)
        trade = self._open_trade_by_order_id(order_id)
        if trade is None:
            raise TwsPlaceOrderGuardError("order_not_found")
        if trade.order.account and trade.order.account != self.assert_paper_identity():
            raise TwsPlaceOrderGuardError("not_paper_account")
        self._ib.cancelOrder(trade.order)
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
        self._ensure_order_mutation_allowed(mode=mode, live_policy=live_policy)
        trade = self._open_trade_by_order_id(order_id)
        if trade is None:
            raise TwsPlaceOrderGuardError("order_not_found")
        if trade.order.account and trade.order.account != self.assert_paper_identity():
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
        trade.order.account = self.assert_paper_identity()
        result = self._ib.placeOrder(trade.contract, trade.order)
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
        self._ensure_order_mutation_allowed(mode=mode, live_policy=live_policy, reducing=True)
        account = self.assert_paper_identity()
        trades = [
            t for t in self._ib.openTrades()
            if t.contract.conId == conid and (not t.order.account or t.order.account == account)
        ]
        canceled_order_ids: list[int] = []
        for trade in trades:
            if trade.isDone():
                continue
            self._ib.cancelOrder(trade.order)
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
        if self.assert_paper_identity() != account:
            raise TwsPlaceOrderGuardError("not_paper_account")
        pos = next((
            p for p in self._ib.positions()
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
        order = Order(account=self.assert_paper_identity(), action=side, orderType="MKT", totalQuantity=quantity, tif="DAY", orderRef=f"ORBIT:TWS:FLATTEN:{conid}")

        trade = self._ib.placeOrder(contract, order)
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

    # Timeframe → (IBKR barSizeSetting, durationStr)
    _TF_MAP: dict[str, tuple[str, str]] = {
        "1m":  ("1 min",   "1 D"),
        "5m":  ("5 mins",  "5 D"),
        "15m": ("15 mins", "10 D"),
        "30m": ("30 mins", "20 D"),
        "4h":  ("4 hours", "30 D"),
        "1D":  ("1 day",   "1 Y"),
        "1W":  ("1 week",  "3 Y"),
    }

    async def get_bars(self, conid: int, timeframe: str) -> BarsResponse:
        """Fetch read-only OHLCV bars for a conid at the requested timeframe.

        Returns an empty bars list when not connected or on any fetch error —
        the caller treats an empty list as "unavailable" without raising.
        Read-only: no order actions, no account data.
        """
        if not self._ib.isConnected():
            return BarsResponse(conid=conid, timeframe=timeframe)

        bar_size, duration = self._TF_MAP[timeframe]  # router validates; KeyError here is a bug
        contract = Contract(conId=conid, secType="STK", exchange="SMART", currency="USD")
        try:
            raw = await self._ib.reqHistoricalDataAsync(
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

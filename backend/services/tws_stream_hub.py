"""TWS stream hub: quote/bar/depth subscriptions, registries, and socket broadcasts.

Stateless collaborator of TwsBrokerAdapter: all registry dicts and the IB
connection stay on the adapter (``self._a``); eventkit handler closures stay
on the adapter as well because eventkit holds handlers weakly.
"""
from __future__ import annotations

import asyncio
import copy
import logging
from datetime import date as date_, datetime, timezone
from dataclasses import dataclass
from time import monotonic_ns

from fastapi import WebSocket
from ib_async import Contract

from models.tws_execution_assistant import (
    BarSnapshot,
    TwsBarUpdateEvent,
    TwsDepthLevel,
    TwsDepthUpdateEvent,
    TwsFillEvent,
    TwsQuoteStreamEvent,
    TwsReconChangedEvent,
    TwsStreamStatusEvent,
    TwsStreamSubscribeRequest,
)
from services.market_data_quality import QUOTE_MAX_AGE_SECONDS, quote_quality
from services.tws_field_values import _EXPECTED_MDT_ERRORS, _MDT_MAP, _quote_val

log = logging.getLogger("services.tws_broker_adapter")


@dataclass(frozen=True)
class TimedQuote:
    event: TwsQuoteStreamEvent
    sequence: int
    callback_ns: int


def _offer(queue: asyncio.Queue, item: TimedQuote | None) -> None:
    if queue.full():
        queue.get_nowait()
    queue.put_nowait(item)


def _quote_fields(ticker: object) -> tuple:
    return (
        _quote_val(getattr(ticker, "last", None)),
        _quote_val(getattr(ticker, "bid", None)),
        _quote_val(getattr(ticker, "ask", None)),
        _quote_val(getattr(ticker, "bidSize", None)),
        _quote_val(getattr(ticker, "askSize", None)),
        _quote_val(getattr(ticker, "high", None)),
        _quote_val(getattr(ticker, "low", None)),
        _quote_val(getattr(ticker, "volume", None)),
    )


def _bar_epoch(last: object) -> int | None:
    try:
        d = last.date
        if isinstance(d, datetime):
            return int(d.timestamp())
        if isinstance(d, date_):
            return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp())
        return None
    except (TypeError, ValueError, AttributeError, OverflowError):
        return None


class TwsStreamHub:
    def __init__(self, adapter) -> None:
        self._a = adapter

    def _stream_channel_key(self, req: TwsStreamSubscribeRequest) -> str:
        if req.channel == "bars":
            return f"bars:{req.timeframe or '5m'}"
        return req.channel

    def _stream_has_other_holder(self, websocket: WebSocket, conid: int, channel_key: str) -> bool:
        for other_ws, conids in self._a._stream_subscriptions.items():
            if other_ws is websocket:
                continue
            if channel_key in conids.get(conid, set()):
                return True
        return False

    def stream_register_socket(self, websocket: WebSocket) -> None:
        self._a._stream_subscriptions.setdefault(websocket, {})

    async def stream_subscribe(self, websocket: WebSocket, req: TwsStreamSubscribeRequest) -> None:
        conids = self._a._stream_subscriptions.setdefault(websocket, {})
        channels = conids.setdefault(req.conid, set())
        channels.add(self._a._stream_channel_key(req))
        if req.channel == "quote":
            await self._a.subscribe_quote(websocket, req.conid)
        elif req.channel == "bars":
            await self._a.subscribe_bars(websocket, req.conid, req.timeframe or "5m")
        elif req.channel == "depth":
            await self._a.subscribe_depth(websocket, req.conid)

    async def stream_unsubscribe(self, websocket: WebSocket, req: TwsStreamSubscribeRequest) -> None:
        channel_key = self._a._stream_channel_key(req)
        if req.channel == "quote":
            self._a.unsubscribe_quote(websocket, req.conid)
            return
        if req.channel == "bars":
            self._a.unsubscribe_bars(websocket, req.conid, req.timeframe or "5m")
            return
        if req.channel == "depth":
            self._a.unsubscribe_depth(websocket, req.conid)
            return
        self._a._remove_stream_ownership(websocket, req.conid, channel_key)

    def stream_cleanup(self, websocket: WebSocket) -> None:
        subscriptions = copy.deepcopy(self._a._stream_subscriptions.get(websocket, {}))
        for conid, channels in subscriptions.items():
            for channel_key in list(channels):
                if channel_key == "quote":
                    self._a.unsubscribe_quote(websocket, conid)
                elif channel_key.startswith("bars:"):
                    self._a.unsubscribe_bars(websocket, conid, channel_key.split(":", 1)[1])
                elif channel_key == "depth":
                    self._a.unsubscribe_depth(websocket, conid)
                else:
                    self._a._remove_stream_ownership(websocket, conid, channel_key)
        self._a._stream_subscriptions.pop(websocket, None)

    def _clear_stream_registry(self) -> None:
        a = self._a
        for state in a._quote_streams.values():
            for queue in state["readers"]:
                _offer(queue, None)
            state["ticker"].updateEvent -= state["update_handler"]
            a._ib.errorEvent -= state["error_handler"]
        for state in a._bar_streams.values():
            state["bar_data_list"].updateEvent -= state["update_handler"]
        for state in a._depth_streams.values():
            state["ticker"].updateEvent -= state["update_handler"]
            a._ib.errorEvent -= state["error_handler"]
        a._stream_subscriptions = {
            websocket: {}
            for websocket in list(a._stream_subscriptions)
            if a.stream_socket_is_open(websocket)
        }
        a._quote_streams = {}
        a._bar_streams = {}
        a._depth_streams = {}

    def _remove_stream_ownership(self, websocket: WebSocket, conid: int, channel_key: str) -> None:
        conids = self._a._stream_subscriptions.setdefault(websocket, {})
        channels = conids.get(conid)
        if not channels:
            return
        channels.discard(channel_key)
        if not channels:
            conids.pop(conid, None)
        if not conids:
            self._a._stream_subscriptions[websocket] = {}

    def _quote_event_payload(
        self, conid: int, ticker: object, captured_errors: list[int],
    ) -> TwsQuoteStreamEvent:
        last, bid, ask, bid_size, ask_size, high, low, volume = _quote_fields(ticker)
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
        entitlement, unavailable_reason = self._a._classify_entitlement(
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

    async def _send_to_sockets(self, predicate, payload) -> None:
        a = self._a
        dead: list[WebSocket] = []
        for websocket, conids in list(a._stream_subscriptions.items()):
            if not predicate(websocket, conids):
                continue
            if not a.stream_socket_is_open(websocket):
                dead.append(websocket)
                continue
            try:
                await websocket.send_json(payload)
            except RuntimeError:
                dead.append(websocket)
        for websocket in dead:
            self._a.stream_cleanup(websocket)

    async def _broadcast_quote_event(self, conid: int) -> None:
        state = self._a._quote_streams.get(conid)
        if not state:
            return
        event = self._a._quote_event_payload(
            conid,
            state["ticker"],
            state["captured_errors"],  # type: ignore[arg-type]
        ).model_dump(mode="json")
        await self._send_to_sockets(lambda _ws, conids: "quote" in conids.get(conid, set()), event)

    async def subscribe_quote(self, websocket: WebSocket, conid: int) -> None:
        self._ensure_quote_stream(conid)

    def _ensure_quote_stream(self, conid: int, contract_info: dict | None = None) -> dict:
        a = self._a
        state = a._quote_streams.get(conid)
        if state:
            return state

        a._ib.reqMarketDataType(4)
        info = contract_info or {}
        contract = Contract(conId=conid, exchange="SMART", currency=info.get("currency", "USD"),
                            secType=info.get("secType", "STK"))
        ticker = a._ib.reqMktData(contract, snapshot=False)
        captured_errors: list[int] = []

        def _on_error(_req_id: int, code: int, _msg: str, contract_arg: object) -> None:
            if getattr(contract_arg, "conId", None) == conid and code in _EXPECTED_MDT_ERRORS:
                captured_errors.append(code)

        def _on_update(*_args: object) -> None:
            self._publish_quote(conid, state)

        a._ib.errorEvent += _on_error
        ticker.updateEvent += _on_update
        state = a._quote_streams[conid] = {
            "contract": contract,
            "ticker": ticker,
            "error_handler": _on_error,
            "update_handler": _on_update,
            "captured_errors": captured_errors,
            "readers": set(),
            "sequence": 0,
        }
        return state

    def _publish_quote(self, conid: int, state: dict) -> None:
        received = monotonic_ns()
        state["sequence"] += 1
        if state["readers"]:
            event = self._a._quote_event_payload(conid, state["ticker"], state["captured_errors"])
            item = TimedQuote(event, state["sequence"], received)
            for queue in state["readers"]:
                _offer(queue, item)
        if self._a._stream_has_other_holder(None, conid, "quote"):
            asyncio.get_running_loop().create_task(self._a._broadcast_quote_event(conid))

    async def watch_quotes(self, conid: int, *, contract_info: dict):
        self._a._require_data_connection()
        state = self._ensure_quote_stream(conid, contract_info)
        queue: asyncio.Queue[TimedQuote | None] = asyncio.Queue(maxsize=1)
        state["readers"].add(queue)
        try:
            while self._a._quote_streams.get(conid) is state:
                try:
                    item = await asyncio.wait_for(queue.get(), QUOTE_MAX_AGE_SECONDS)
                except TimeoutError:
                    yield None
                    continue
                if item is None:
                    return
                yield item
        finally:
            state["readers"].discard(queue)
            if self._a._quote_streams.get(conid) is state:
                self._release_quote_if_unused(conid)

    def unsubscribe_quote(self, websocket: WebSocket, conid: int) -> None:
        self._a._remove_stream_ownership(websocket, conid, "quote")
        self._release_quote_if_unused(conid)

    def _release_quote_if_unused(self, conid: int) -> None:
        state = self._a._quote_streams.get(conid)
        if not state or state["readers"] or self._a._stream_has_other_holder(None, conid, "quote"):
            return
        self._a._quote_streams.pop(conid)
        ticker = state["ticker"]
        ticker.updateEvent -= state["update_handler"]
        self._a._ib.errorEvent -= state["error_handler"]
        self._a._ib.cancelMktData(state["contract"])

    async def _broadcast_bar_event(self, conid: int, timeframe: str) -> None:
        state = self._a._bar_streams.get((conid, timeframe))
        if not state:
            return
        bar_data_list = state["bar_data_list"]
        if not bar_data_list:
            return
        last = bar_data_list[-1]
        t = _bar_epoch(last)
        if t is None:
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
        await self._send_to_sockets(lambda _ws, conids: channel_key in conids.get(conid, set()), event)

    async def subscribe_bars(self, websocket: WebSocket, conid: int, timeframe: str) -> None:
        a = self._a
        key = (conid, timeframe)
        if key in a._bar_streams:
            return

        bar_size, duration = a._TF_MAP[timeframe]  # router/model validates; KeyError here is a bug
        contract = Contract(conId=conid, secType="STK", exchange="SMART", currency="USD")
        try:
            bar_data_list = await a._ib.reqHistoricalDataAsync(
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
            loop.create_task(self._a._broadcast_bar_event(conid, timeframe))

        bar_data_list.updateEvent += _on_bar_update
        a._bar_streams[key] = {
            "bar_data_list": bar_data_list,
            "update_handler": _on_bar_update,
        }

    def unsubscribe_bars(self, websocket: WebSocket, conid: int, timeframe: str) -> None:
        channel_key = f"bars:{timeframe}"
        self._a._remove_stream_ownership(websocket, conid, channel_key)
        if self._a._stream_has_other_holder(websocket, conid, channel_key):
            return
        state = self._a._bar_streams.pop((conid, timeframe), None)
        if not state:
            return
        bar_data_list = state["bar_data_list"]
        bar_data_list.updateEvent -= state["update_handler"]
        self._a._ib.cancelHistoricalData(bar_data_list)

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
        state = self._a._depth_streams.get(conid)
        if not state:
            return
        event = self._a._depth_event_payload(conid, state["ticker"], state["error_msg"]).model_dump()
        await self._send_to_sockets(lambda _ws, conids: "depth" in conids.get(conid, set()), event)

    async def subscribe_depth(self, websocket: WebSocket, conid: int) -> None:
        a = self._a
        if conid in a._depth_streams:
            return

        contract = Contract(conId=conid, exchange="SMART", currency="USD", secType="STK")
        ticker = a._ib.reqMktDepth(contract, numRows=5)

        def _on_error(_req_id: int, code: int, msg: str, contract_arg: object) -> None:
            # Depth failures never surface via marketDataType/10089/10090 — reqMktDepth
            # never raises and an unentitled sub just stays silently empty. The real
            # error (309/2152/10092/etc.) only arrives here, scoped to this conid.
            if getattr(contract_arg, "conId", None) != conid:
                return
            state = a._depth_streams.get(conid)
            if not state:
                return
            state["error_msg"] = msg or f"Depth data unavailable (error {code})."
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return
            loop.create_task(self._a._broadcast_depth_event(conid))

        def _on_update(*_args: object) -> None:
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return
            loop.create_task(self._a._broadcast_depth_event(conid))

        a._ib.errorEvent += _on_error
        ticker.updateEvent += _on_update
        a._depth_streams[conid] = {
            "contract": contract,
            "ticker": ticker,
            "error_handler": _on_error,
            "update_handler": _on_update,
            "error_msg": None,
        }

    def unsubscribe_depth(self, websocket: WebSocket, conid: int) -> None:
        self._a._remove_stream_ownership(websocket, conid, "depth")
        if self._a._stream_has_other_holder(websocket, conid, "depth"):
            return
        state = self._a._depth_streams.pop(conid, None)
        if not state:
            return
        ticker = state["ticker"]
        ticker.updateEvent -= state["update_handler"]
        self._a._ib.errorEvent -= state["error_handler"]
        self._a._ib.cancelMktDepth(state["contract"])

    async def _broadcast_stream_status(self, connected: bool) -> None:
        event = TwsStreamStatusEvent(connected=connected).model_dump()
        await self._send_to_sockets(lambda _ws, _conids: True, event)

    async def _debounced_recon_broadcast(self) -> None:
        # ponytail: trailing-edge debounce — a single fill fires orderStatus +
        # execDetails + position events, this coalesces the burst into one push.
        await asyncio.sleep(0.3)
        await self._a._broadcast_recon_changed()

    async def _broadcast_recon_changed(self) -> None:
        event = TwsReconChangedEvent().model_dump()
        await self._send_to_sockets(lambda _ws, _conids: True, event)

    async def _broadcast_fill(self, event: TwsFillEvent) -> None:
        payload = event.model_dump()
        await self._send_to_sockets(lambda _ws, _conids: True, payload)

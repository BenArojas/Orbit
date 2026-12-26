"""Shared SMART equity market-depth producer with request-ID isolation and coalescing."""
from __future__ import annotations

import asyncio
import logging
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from time import monotonic

from fastapi import WebSocket
from ib_async import Contract

from models.tws_execution_assistant import (
    DepthStreamStatus,
    MarketDataType,
    TwsDepthLevel,
    TwsDepthUpdateEvent,
    TwsQuoteStreamEvent,
)

log = logging.getLogger("services.tws_depth")

_DEPTH_NUM_ROWS = 5
_RESET_CODE = 317
_BENIGN_CODES: frozenset[int] = frozenset({2104, 2106, 2107, 2108, 2158})
_DEPTH_ERROR_REASONS: dict[int, str] = {
    309: "IBKR concurrent market depth limit reached.",
    354: "IBKR requires a market depth subscription for this stock.",
    2152: "IBKR exchange permissions are required for depth on this stock.",
    10089: "IBKR requires a market depth subscription for this stock.",
    10090: "Partial depth permissions only for this stock.",
    10092: "IBKR does not support market depth for this contract.",
    10197: "Competing IBKR session is holding market data.",
    200: "Market depth is unavailable for this contract.",
    321: "IBKR rejected the market depth request.",
    322: "IBKR market depth limit reached.",
}


def _clean_levels(raw: object) -> tuple[TwsDepthLevel, ...]:
    levels: list[TwsDepthLevel] = []
    for item in raw or ():
        price = getattr(item, "price", None)
        size = getattr(item, "size", None)
        if not isinstance(price, (int, float)) or not isinstance(size, (int, float)):
            continue
        p, s = float(price), float(size)
        if not (math.isfinite(p) and math.isfinite(s) and p > 0 and s > 0):
            continue
        mm = getattr(item, "marketMaker", None) or getattr(item, "market_maker", None)
        levels.append(TwsDepthLevel(price=p, size=s, market_maker=str(mm) if mm else None))
    return tuple(levels)


def _levels_key(levels: tuple[TwsDepthLevel, ...]) -> tuple[tuple[float, float, str | None], ...]:
    return tuple((lv.price, lv.size, lv.market_maker) for lv in levels)


def _depth_req_id(ib: object, ticker: object) -> int | None:
    wrapper = getattr(ib, "wrapper", None)
    if wrapper is None:
        return None
    mapping = getattr(wrapper, "ticker2ReqId", None)
    if not isinstance(mapping, dict):
        return None
    depth_map = mapping.get("mktDepth")
    if not isinstance(depth_map, dict):
        return None
    req_id = depth_map.get(ticker)
    if not isinstance(req_id, int) or req_id <= 0:
        return None
    reverse = getattr(wrapper, "reqId2Ticker", None)
    if not isinstance(reverse, dict) or reverse.get(req_id) is not ticker:
        return None
    return req_id


def _map_depth_error(code: int, msg: str) -> str:
    if code in _DEPTH_ERROR_REASONS:
        return _DEPTH_ERROR_REASONS[code]
    text = (msg or "").strip()
    return text if text and len(text) <= 140 else f"Market depth unavailable (IBKR error {code})."


@dataclass
class _ConsumerSlot:
    websocket: WebSocket
    pending: dict[str, object] | None = None
    ready: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task | None = None
    closed: bool = False


@dataclass
class _DepthProducer:
    conid: int
    connection_id: str
    contract: Contract
    ticker: object
    req_id: int
    update_handler: object
    error_handler: object
    consumers: dict[WebSocket, _ConsumerSlot] = field(default_factory=dict)
    sequence: int = 0
    observed_at: datetime | None = None
    depth_status: DepthStreamStatus = "waiting"
    entitlement: MarketDataType = "unknown"
    error_code: int | None = None
    unavailable_reason: str | None = None
    bids: tuple[TwsDepthLevel, ...] = ()
    asks: tuple[TwsDepthLevel, ...] = ()
    last_book: tuple = ((), ())
    last_emit_mono: float = 0.0
    flush_handle: asyncio.TimerHandle | None = None
    pending_flush: bool = False
    active: bool = True
    terminal: bool = False


class DepthStreams:
    """Manages shared SMART equity market-depth producers across WebSocket listeners."""

    def __init__(
        self,
        adapter,
        *,
        max_emit_hz: float = 10.0,
        send_timeout_sec: float = 1.0,
        clock=monotonic,
        utc_now=lambda: datetime.now(timezone.utc),
    ) -> None:
        self._a = adapter
        self._min_interval = 1.0 / max(1.0, max_emit_hz)
        self._send_timeout = max(0.05, send_timeout_sec)
        self._clock = clock
        self._utc_now = utc_now
        self._producers: dict[tuple[str, int], _DepthProducer] = {}
        self._quotes: dict[tuple[WebSocket, int], tuple[asyncio.Task, object, asyncio.Queue, str]] = {}

    def _connection_id(self) -> str | None:
        if not self._a.is_connected():
            return None
        return getattr(self._a, "_connection_id", None)

    def _build_event(self, p: _DepthProducer) -> TwsDepthUpdateEvent:
        return TwsDepthUpdateEvent(
            conid=p.conid,
            bids=list(p.bids),
            asks=list(p.asks),
            entitlement=p.entitlement,
            unavailable_reason=p.unavailable_reason,
            connection_id=p.connection_id,
            sequence=p.sequence,
            observed_at=p.observed_at,
            depth_status=p.depth_status,
            error_code=p.error_code,
            is_smart_depth=True,
        )

    def snapshot_payload(
        self, conid: int, ticker: object | None = None, error_msg: str | None = None,
    ) -> TwsDepthUpdateEvent:
        cid = self._connection_id()
        producer = self._producers.get((cid, conid)) if cid else None
        if producer is not None:
            return self._build_event(producer)
        if error_msg is not None:
            return TwsDepthUpdateEvent(
                conid=conid, entitlement="unavailable", unavailable_reason=error_msg,
                connection_id=cid, depth_status="unavailable", is_smart_depth=True,
            )
        bids = list(_clean_levels(getattr(ticker, "domBids", ())))
        asks = list(_clean_levels(getattr(ticker, "domAsks", ())))
        status: DepthStreamStatus = "ready" if (bids or asks) else "waiting"
        return TwsDepthUpdateEvent(
            conid=conid, bids=bids, asks=asks,
            entitlement="live" if status == "ready" else "unknown",
            connection_id=cid, depth_status=status, is_smart_depth=True,
        )

    async def _verify_smart_equity(self, conid: int) -> tuple[Contract | None, str | None]:
        if conid <= 0:
            return None, "Level 2 depth requires a valid stock contract."
        meta = self._a._contract_metadata_cache.get(conid)
        if meta is None:
            try:
                meta = await self._a.contract_metadata(conid)
            except Exception:
                return None, "Unable to verify SMART equity contract for depth."
        if not isinstance(meta, dict) or meta.get("conid") != conid:
            return None, "Contract identity could not be verified for depth."
        if str(meta.get("secType") or "").upper() != "STK":
            return None, "Market depth is only available for verified stocks."
        if str(meta.get("exchange") or "").upper() != "SMART":
            return None, "Market depth requires a verified SMART-routed stock."
        currency = str(meta.get("currency") or "").upper()
        if currency != "USD":
            return None, "This depth view requires a USD stock."
        kwargs: dict[str, object] = {
            "conId": conid, "secType": "STK", "exchange": "SMART", "currency": currency,
        }
        primary = str(meta.get("listingExchange") or "").upper()
        if primary and primary != "SMART":
            kwargs["primaryExchange"] = primary
        return Contract(**kwargs), None

    async def _send_unavailable(
        self, websocket: WebSocket, conid: int, cid: str | None, reason: str, code: int | None = None,
    ) -> None:
        event = TwsDepthUpdateEvent(
            conid=conid, entitlement="unavailable", unavailable_reason=reason,
            connection_id=cid, sequence=1, observed_at=None,
            depth_status="unavailable", error_code=code, is_smart_depth=True,
        ).model_dump(mode="json")
        if not self._a.stream_socket_is_open(websocket):
            return
        try:
            await asyncio.wait_for(websocket.send_json(event), timeout=self._send_timeout)
        except Exception:
            self._a.stream_cleanup(websocket)

    async def subscribe(self, websocket: WebSocket, conid: int) -> None:
        cid = self._connection_id()
        if cid is None:
            await self._send_unavailable(websocket, conid, None, "IBKR is disconnected.")
            return
        key = (cid, conid)
        producer = self._producers.get(key)
        if producer is not None and producer.active:
            self._attach_consumer(producer, websocket)
            return
        contract, err = await self._verify_smart_equity(conid)
        if err is not None or contract is None or self._connection_id() != cid:
            await self._send_unavailable(websocket, conid, cid, err or "IBKR session changed.")
            return
        if not self._socket_still_wants_depth(websocket, conid):
            return
        producer = self._producers.get(key)
        if producer is not None and producer.active:
            self._attach_consumer(producer, websocket)
            return
        producer, start_err = self._start_producer(cid, conid, contract)
        if start_err is not None or producer is None:
            await self._send_unavailable(websocket, conid, cid, start_err or "Market depth unavailable.")
            return
        self._producers[key] = producer
        self._a._depth_streams[conid] = {"producer": producer, "contract": contract, "ticker": producer.ticker}
        self._attach_consumer(producer, websocket)

    async def subscribe_quote(self, websocket: WebSocket, conid: int) -> None:
        key = websocket, conid
        cid = self._connection_id()
        if key in self._quotes or not cid:
            return
        contract, _ = await self._verify_smart_equity(conid)
        if contract is None or cid != self._connection_id() or not self._socket_still_wants_depth(*key):
            return
        pool = self._a._quote_pool
        if not pool.is_active():
            return
        meta = self._a._contract_metadata_cache.get(conid)
        owner = f"depth:{cid}:{conid}"
        try:
            snap = pool.try_discovery_quote(conid, meta, owner)
            entry = pool._entries.get(conid)
            if not entry:
                return
            updates = asyncio.Queue(maxsize=1)
            entry.subscribers.add(updates)
            task = asyncio.create_task(self._read_quotes(key, cid, updates))
            self._quotes[key] = task, entry, updates, owner
            if snap is not None:
                await self._send_quote(websocket, conid, snap)
        except Exception as exc:
            self.unsubscribe_quote(websocket, conid)
            log.debug("Depth quote unavailable for %s: %s", conid, exc)

    async def _send_quote(self, websocket, conid, snap):
        event = TwsQuoteStreamEvent(
            conid=conid, bid=snap.bid, ask=snap.ask, bid_size=snap.bid_size, ask_size=snap.ask_size,
            entitlement=snap.market_data_type, received_at=snap.received_at, age_seconds=snap.age_seconds,
            freshness=snap.freshness, unavailable_reason=snap.unavailable_reason,
        )
        await asyncio.wait_for(websocket.send_json(event.model_dump(mode="json")), self._send_timeout)

    async def _read_quotes(self, key, cid, updates):
        websocket, conid = key
        pool = self._a._quote_pool
        previous = None
        try:
            while cid == self._connection_id() and self._a.stream_socket_is_open(websocket):
                pool.renew_discovery(conid)
                try:
                    item = await asyncio.wait_for(updates.get(), 4)
                except asyncio.TimeoutError:
                    continue
                if item is None or cid != self._connection_id():
                    return
                snap = item.snapshot
                signature = snap.received_at, snap.bid, snap.ask, snap.market_data_type
                if signature != previous:
                    await self._send_quote(websocket, conid, snap)
                    previous = signature
                    await asyncio.sleep(self._min_interval)
        except Exception:
            self._a.stream_cleanup(websocket)
        finally:
            if self._quotes.get(key, (None,))[0] is asyncio.current_task():
                self.unsubscribe_quote(websocket, conid)

    def unsubscribe_quote(self, websocket, conid) -> None:
        self._a._streams._remove_stream_ownership(websocket, conid, "depth_quote")
        subscription = self._quotes.pop((websocket, conid), None)
        if subscription is None:
            return
        task, entry, updates, owner = subscription
        entry.subscribers.discard(updates)
        task.cancel()
        if not any(other[3] == owner for other in self._quotes.values()):
            self._a._quote_pool.release_discovery(owner)

    def _socket_still_wants_depth(self, websocket: WebSocket, conid: int) -> bool:
        if not self._a.stream_socket_is_open(websocket):
            return False
        subs = self._a._stream_subscriptions.get(websocket, {})
        return "depth" in subs.get(conid, set())

    def _start_producer(
        self, cid: str, conid: int, contract: Contract,
    ) -> tuple[_DepthProducer | None, str | None]:
        try:
            ticker = self._a._ib.reqMktDepth(contract, numRows=_DEPTH_NUM_ROWS, isSmartDepth=True)
        except Exception as exc:
            log.warning("reqMktDepth failed conid=%s: %s", conid, exc)
            return None, "Failed to start market depth subscription."
        req_id = _depth_req_id(self._a._ib, ticker)
        if req_id is None:
            self._safe_cancel_ib(contract)
            return None, "Unable to isolate IBKR depth request ID."
        producer = _DepthProducer(
            conid=conid, connection_id=cid, contract=contract, ticker=ticker,
            req_id=req_id, update_handler=None, error_handler=None,
        )
        producer.update_handler = lambda *_args: self._on_ticker_update(producer)
        producer.error_handler = lambda rid, code, msg, _c: self._on_ib_error(producer, rid, code, msg)
        self._a._ib.errorEvent += producer.error_handler
        ticker.updateEvent += producer.update_handler
        return producer, None

    def _attach_consumer(self, producer: _DepthProducer, websocket: WebSocket) -> None:
        slot = producer.consumers.get(websocket)
        if slot is None:
            slot = _ConsumerSlot(websocket=websocket)
            producer.consumers[websocket] = slot
            slot.task = asyncio.get_running_loop().create_task(self._consumer_loop(producer, slot))
        if producer.sequence > 0 or producer.depth_status != "waiting":
            self._offer_slot(slot, self._build_event(producer).model_dump(mode="json"))

    def _offer_slot(self, slot: _ConsumerSlot, payload: dict[str, object]) -> None:
        if slot.closed:
            return
        slot.pending = payload
        slot.ready.set()

    async def _consumer_loop(self, producer: _DepthProducer, slot: _ConsumerSlot) -> None:
        while not slot.closed and producer.active:
            await slot.ready.wait()
            slot.ready.clear()
            payload = slot.pending
            slot.pending = None
            if payload is None or slot.closed:
                continue
            if self._connection_id() != producer.connection_id:
                break
            if not self._a.stream_socket_is_open(slot.websocket):
                self._fail_consumer(producer, slot)
                return
            try:
                await asyncio.wait_for(slot.websocket.send_json(payload), timeout=self._send_timeout)
            except Exception:
                self._fail_consumer(producer, slot)
                return

    def _fail_consumer(self, producer: _DepthProducer, slot: _ConsumerSlot) -> None:
        slot.closed = True
        slot.pending = None
        producer.consumers.pop(slot.websocket, None)
        if not producer.consumers:
            self._teardown_producer(producer)
        try:
            self._a.stream_cleanup(slot.websocket)
        except Exception:
            pass

    def _on_ticker_update(self, producer: _DepthProducer) -> None:
        if not producer.active or producer.terminal or self._connection_id() != producer.connection_id:
            return
        bids = _clean_levels(getattr(producer.ticker, "domBids", ()))
        asks = _clean_levels(getattr(producer.ticker, "domAsks", ()))
        book_key = (_levels_key(bids), _levels_key(asks))
        dom_ticks = getattr(producer.ticker, "domTicks", None)
        if producer.depth_status == "reset" and not bids and not asks:
            return
        if not dom_ticks and book_key == producer.last_book:
            return
        if not bids and not asks and producer.last_book == ((), ()):
            return
        producer.bids, producer.asks, producer.last_book = bids, asks, book_key
        producer.sequence += 1
        producer.observed_at = self._utc_now() if bids or asks else None
        producer.depth_status = "ready" if bids or asks else "waiting"
        producer.entitlement = "live"
        producer.error_code = None
        producer.unavailable_reason = None
        self._schedule_coalesced_emit(producer)

    def _on_ib_error(self, producer: _DepthProducer, req_id: int, code: int, msg: str) -> None:
        if not producer.active or producer.terminal or self._connection_id() != producer.connection_id:
            return
        if req_id != producer.req_id or code in _BENIGN_CODES:
            return
        self._cancel_flush(producer)
        producer.bids, producer.asks, producer.last_book = (), (), ((), ())
        producer.sequence += 1
        producer.observed_at = None
        producer.error_code = code
        if code == _RESET_CODE:
            producer.depth_status = "reset"
            producer.entitlement = "live"
            producer.unavailable_reason = None
            self._emit_immediate(producer)
            return
        producer.depth_status = "unavailable"
        producer.entitlement = "unavailable"
        producer.unavailable_reason = _map_depth_error(code, msg)
        producer.terminal = True
        self._emit_immediate(producer)

    def _schedule_coalesced_emit(self, producer: _DepthProducer) -> None:
        now = self._clock()
        elapsed = now - producer.last_emit_mono
        if elapsed >= self._min_interval and not producer.pending_flush:
            self._emit_now(producer, now)
            return
        producer.pending_flush = True
        if producer.flush_handle is not None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        delay = max(0.0, self._min_interval - elapsed)
        producer.flush_handle = loop.call_later(delay, self._flush_pending, producer)

    def _flush_pending(self, producer: _DepthProducer) -> None:
        producer.flush_handle = None
        if not producer.active or not producer.pending_flush:
            return
        producer.pending_flush = False
        if self._connection_id() != producer.connection_id:
            return
        self._emit_now(producer, self._clock())

    def _emit_now(self, producer: _DepthProducer, now_mono: float) -> None:
        producer.last_emit_mono = now_mono
        payload = self._build_event(producer).model_dump(mode="json")
        for slot in list(producer.consumers.values()):
            self._offer_slot(slot, payload)

    def _emit_immediate(self, producer: _DepthProducer) -> None:
        self._cancel_flush(producer)
        payload = self._build_event(producer).model_dump(mode="json")
        for slot in list(producer.consumers.values()):
            self._offer_slot(slot, payload)

    def _cancel_flush(self, producer: _DepthProducer) -> None:
        producer.pending_flush = False
        if producer.flush_handle is not None:
            producer.flush_handle.cancel()
            producer.flush_handle = None

    def unsubscribe(self, websocket: WebSocket, conid: int) -> None:
        self._a._streams._remove_stream_ownership(websocket, conid, "depth")
        for key, producer in list(self._producers.items()):
            if key[1] != conid:
                continue
            slot = producer.consumers.pop(websocket, None)
            if slot is not None:
                self._stop_slot(slot)
            if not producer.consumers:
                self._teardown_producer(producer)

    def _stop_slot(self, slot: _ConsumerSlot) -> None:
        slot.closed = True
        slot.pending = None
        slot.ready.set()
        if slot.task is not None and not slot.task.done():
            slot.task.cancel()

    def _teardown_producer(self, producer: _DepthProducer) -> None:
        if not producer.active:
            return
        producer.active = False
        self._cancel_flush(producer)
        self._producers.pop((producer.connection_id, producer.conid), None)
        entry = self._a._depth_streams.get(producer.conid)
        if entry and entry.get("producer") is producer:
            self._a._depth_streams.pop(producer.conid, None)
        for slot in list(producer.consumers.values()):
            self._stop_slot(slot)
        producer.consumers.clear()
        try:
            producer.ticker.updateEvent -= producer.update_handler
        except Exception:
            pass
        try:
            self._a._ib.errorEvent -= producer.error_handler
        except Exception:
            pass
        self._safe_cancel_ib(producer.contract)

    def _safe_cancel_ib(self, contract: Contract) -> None:
        if not self._a._ib.isConnected():
            return
        try:
            self._a._ib.cancelMktDepth(contract, isSmartDepth=True)
        except Exception as exc:
            log.debug("cancelMktDepth ignored error: %s", exc)

    def reset(self) -> None:
        for websocket, conid in list(self._quotes):
            self.unsubscribe_quote(websocket, conid)
        for producer in list(self._producers.values()):
            self._teardown_producer(producer)
        self._producers.clear()
        self._a._depth_streams.clear()

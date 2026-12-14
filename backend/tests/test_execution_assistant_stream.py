from __future__ import annotations

import asyncio
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketState

from models.tws_execution_assistant import TwsStreamSubscribeRequest
from routers.tws_stream import router as tws_stream_router
from services.tws_broker_adapter import TwsBrokerAdapter


class _CallableEvent:
    def __init__(self) -> None:
        self._handlers: list[object] = []

    def __iadd__(self, handler: object):
        self._handlers.append(handler)
        return self

    def __isub__(self, handler: object):
        self._handlers.remove(handler)
        return self

    def emit(self, *args: object) -> None:
        for handler in self._handlers:
            handler(*args)


def test_get_quote_maps_10090_to_partial():
    from ib_async import Contract as IbContract, Ticker

    class _FakeIB:
        def __init__(self, code: int, message: str) -> None:
            self.errorEvent = _CallableEvent()
            self._code = code
            self._message = message

        def isConnected(self) -> bool:
            return True

        def reqMarketDataType(self, _mdt: int) -> None:
            pass

        async def reqTickersAsync(self, *contracts):
            self.errorEvent.emit(
                1,
                self._code,
                self._message,
                contracts[0] if contracts else None,
            )
            return [Ticker(contract=contracts[0] if contracts else IbContract())]

        def cancelMktData(self, _contract: object) -> None:
            pass

    adapter = TwsBrokerAdapter()
    adapter._ib = _FakeIB(10090, "Part of requested market data is not subscribed.")  # type: ignore[assignment]
    adapter._state = "connected"

    result = asyncio.run(adapter.get_quote(123))

    assert result.market_data_type == "partial"
    assert result.error_code == 10090
    assert result.unavailable_reason == "Partial market data subscription — some fields may be missing."
    assert result.is_delayed is False

    # 10197: another IBKR session (paper borrows its live user's market data) is holding it.
    adapter._ib = _FakeIB(10197, "No market data during competing live session")  # type: ignore[assignment]
    result_10197 = asyncio.run(adapter.get_quote(123))
    assert result_10197.market_data_type == "unavailable" and "log out" in (result_10197.unavailable_reason or "").lower()


def test_stream_quote_prefers_ticker_data_over_10089_warning():
    class _FakeTicker:
        def __init__(self, contract: object) -> None:
            self.contract = contract
            self.updateEvent = _CallableEvent()
            self.last = None
            self.bid = None
            self.ask = None
            self.bidSize = None
            self.askSize = None
            self.high = None
            self.low = None
            self.volume = None
            self.marketDataType = 0

    class _FakeIB:
        def __init__(self) -> None:
            self.errorEvent = _CallableEvent()
            self.tickers: dict[int, _FakeTicker] = {}

        def isConnected(self) -> bool:
            return True

        def reqMarketDataType(self, _mdt: int) -> None:
            pass

        def reqMktData(self, contract: object, snapshot: bool = False):
            assert snapshot is False
            ticker = _FakeTicker(contract)
            self.tickers[contract.conId] = ticker
            return ticker

        def cancelMktData(self, _contract: object) -> None:
            pass

    class _WebSocketStub:
        def __init__(self) -> None:
            self.sent: list[dict[str, object]] = []
            self.client_state = WebSocketState.CONNECTED
            self.application_state = WebSocketState.CONNECTED

        async def send_json(self, payload: dict[str, object]) -> None:
            self.sent.append(payload)

    adapter = TwsBrokerAdapter()
    adapter._ib = _FakeIB()  # type: ignore[assignment]
    adapter._state = "connected"
    websocket = _WebSocketStub()

    async def _exercise() -> None:
        await adapter.stream_subscribe(
            websocket,  # type: ignore[arg-type]
            TwsStreamSubscribeRequest(action="subscribe", channel="quote", conid=123),
        )
        adapter._ib.errorEvent.emit(1, 10089, "warning", SimpleNamespace(conId=123))
        ticker = adapter._ib.tickers[123]
        ticker.last = 101.25
        ticker.marketDataType = 3
        ticker.updateEvent.emit(ticker)
        await asyncio.sleep(0)

        await adapter.stream_subscribe(
            websocket,  # type: ignore[arg-type]
            TwsStreamSubscribeRequest(action="subscribe", channel="quote", conid=456),
        )
        adapter._ib.errorEvent.emit(2, 10089, "warning", SimpleNamespace(conId=456))
        adapter._ib.tickers[456].updateEvent.emit(adapter._ib.tickers[456])
        await asyncio.sleep(0)

    asyncio.run(_exercise())

    assert websocket.sent[0]["conid"] == 123
    assert websocket.sent[0]["entitlement"] == "delayed"
    assert websocket.sent[0]["unavailable_reason"] is None
    assert websocket.sent[1]["conid"] == 456
    assert websocket.sent[1]["entitlement"] == "unavailable"
    assert websocket.sent[1]["unavailable_reason"] == "API market data subscription required; delayed market data may be available."


def _smart_meta(conid: int, symbol: str = "NVDA", sec_type: str = "STK", exchange: str = "SMART") -> dict:
    return {
        "conid": conid, "symbol": symbol, "secType": sec_type,
        "exchange": exchange, "listingExchange": "NASDAQ", "currency": "USD",
    }


class _DepthFakeTicker:
    def __init__(self, contract: object) -> None:
        self.contract = contract
        self.updateEvent = _CallableEvent()
        self.domBids: list[object] = []
        self.domAsks: list[object] = []
        self.domTicks: list[object] = []


class _DepthFakeIB:
    def __init__(self, *, register_req_id: bool = True) -> None:
        self.errorEvent = _CallableEvent()
        self.tickers: dict[int, _DepthFakeTicker] = {}
        self.req_calls: list[tuple[object, int, bool]] = []
        self.cancelled: list[tuple[object, bool]] = []
        self._next_req_id = 100
        self._register_req_id = register_req_id
        self.wrapper = SimpleNamespace(ticker2ReqId={"mktDepth": {}}, reqId2Ticker={})

    def isConnected(self) -> bool:
        return True

    def reqMktDepth(self, contract: object, numRows: int = 5, isSmartDepth: bool = False):
        self.req_calls.append((contract, numRows, isSmartDepth))
        ticker = _DepthFakeTicker(contract)
        self.tickers[contract.conId] = ticker
        if self._register_req_id:
            self._next_req_id += 1
            rid = self._next_req_id
            self.wrapper.ticker2ReqId["mktDepth"][ticker] = rid
            self.wrapper.reqId2Ticker[rid] = ticker
        return ticker

    def cancelMktDepth(self, contract: object, isSmartDepth: bool = False) -> None:
        self.cancelled.append((contract, isSmartDepth))


class _WsStub:
    def __init__(self, *, slow: bool = False) -> None:
        self.sent: list[dict[str, object]] = []
        self.client_state = WebSocketState.CONNECTED
        self.application_state = WebSocketState.CONNECTED
        self._slow = slow

    async def send_json(self, payload: dict[str, object]) -> None:
        if self._slow:
            await asyncio.sleep(5.0)
        self.sent.append(payload)


def test_normal_scanner_cancellation_does_not_reduce_history_budget():
    adapter = TwsBrokerAdapter()
    original = adapter._coalescer.current_limit()
    adapter._ib.errorEvent.emit(1, 162, "API scanner subscription cancelled: 1", None)
    adapter._ib.errorEvent.emit(2, 162, "API historical data query cancelled: 2", None)
    assert adapter._coalescer.current_limit() == original
    adapter._ib.errorEvent.emit(2, 162, "Historical data pacing violation", None)
    assert adapter._coalescer.current_limit() < original


def test_bar_stream_requests_and_releases_every_supported_timeframe():
    from typing import get_args
    from models.tws_execution_assistant import TwsTimeframe

    async def run():
        adapter = TwsBrokerAdapter()
        ws = _WsStub()
        cancelled = []

        async def request(contract, **kwargs):
            assert contract.conId == 123 and kwargs["keepUpToDate"] and kwargs["useRTH"]
            assert kwargs["barSizeSetting"] and kwargs["durationStr"]
            return SimpleNamespace(updateEvent=_CallableEvent())

        adapter._ib = SimpleNamespace(reqHistoricalDataAsync=request, cancelHistoricalData=cancelled.append)
        for tf in get_args(TwsTimeframe):
            req = TwsStreamSubscribeRequest(action="subscribe", channel="bars", conid=123, timeframe=tf)
            await adapter.stream_subscribe(ws, req)
            assert (123, tf) in adapter._bar_streams
            adapter.stream_cleanup(ws)
            assert not adapter._bar_streams
        assert len(cancelled) == len(get_args(TwsTimeframe))

    asyncio.run(run())


def _make_depth_adapter(ib: _DepthFakeIB, *, connection_id: str = "conn-1") -> TwsBrokerAdapter:
    adapter = TwsBrokerAdapter()
    adapter._ib = ib  # type: ignore[assignment]
    adapter._state = "connected"
    adapter._connection_id = connection_id
    adapter._contract_metadata_cache[123] = _smart_meta(123)
    return adapter


def test_stream_depth_emits_levels_and_unavailable_on_error():
    from ib_async.objects import DOMLevel

    ib = _DepthFakeIB()
    adapter = _make_depth_adapter(ib)
    websocket = _WsStub()

    async def _exercise() -> None:
        await adapter.stream_subscribe(
            websocket,  # type: ignore[arg-type]
            TwsStreamSubscribeRequest(action="subscribe", channel="depth", conid=123),
        )
        ticker = ib.tickers[123]
        depth_req_id = ib.wrapper.ticker2ReqId["mktDepth"][ticker]

        ticker.domBids = [DOMLevel(price=99.5, size=200, marketMaker="ARCA")]
        ticker.domAsks = [DOMLevel(price=99.6, size=150, marketMaker="NSDQ")]
        ticker.domTicks = [SimpleNamespace(operation=0)]
        ticker.updateEvent.emit(ticker)
        await asyncio.sleep(0.02)

        # Unrelated error for same conid with a DIFFERENT reqId must be ignored.
        ib.errorEvent.emit(depth_req_id + 99, 10092, "Other request error", SimpleNamespace(conId=123))
        await asyncio.sleep(0.02)
        assert len(websocket.sent) == 1

        # Matching depth reqId denial surfaces immediately.
        ib.errorEvent.emit(depth_req_id, 10092, "Deep market data is not supported.", SimpleNamespace(conId=123))
        await asyncio.sleep(0.02)
        adapter.stream_cleanup(websocket)  # type: ignore[arg-type]

    asyncio.run(_exercise())

    assert len(ib.req_calls) == 1 and ib.req_calls[0][1:] == (5, True)
    assert len(ib.cancelled) == 1 and ib.cancelled[0] == (ib.req_calls[0][0], True)
    assert websocket.sent[0]["entitlement"] == "live"
    assert websocket.sent[0]["depth_status"] == "ready"
    assert websocket.sent[0]["is_smart_depth"] is True
    assert websocket.sent[0]["connection_id"] == "conn-1"
    assert websocket.sent[0]["bids"] == [{"price": 99.5, "size": 200.0, "market_maker": "ARCA"}]
    assert websocket.sent[0]["asks"] == [{"price": 99.6, "size": 150.0, "market_maker": "NSDQ"}]

    assert websocket.sent[1]["entitlement"] == "unavailable"
    assert websocket.sent[1]["depth_status"] == "unavailable"
    assert websocket.sent[1]["error_code"] == 10092
    assert websocket.sent[1]["bids"] == []
    assert websocket.sent[1]["asks"] == []


def test_depth_shared_producer_replay_and_last_release():
    from datetime import datetime, timezone
    from ib_async.objects import DOMLevel
    from services.tws_depth import DepthStreams

    now_box = [datetime(2026, 12, 13, 15, 0, 0, tzinfo=timezone.utc)]
    mono_box = [10.0]
    ib = _DepthFakeIB()
    adapter = _make_depth_adapter(ib)
    adapter._streams._depth = DepthStreams(
        adapter, clock=lambda: mono_box[0], utc_now=lambda: now_box[0],
    )
    ws1, ws2 = _WsStub(), _WsStub()

    async def _exercise() -> None:
        req = TwsStreamSubscribeRequest(action="subscribe", channel="depth", conid=123)
        await adapter.stream_subscribe(ws1, req)  # type: ignore[arg-type]
        ticker = ib.tickers[123]
        ticker.domBids = [DOMLevel(99.96, 450, "NSDQ")]
        ticker.domAsks = [DOMLevel(99.98, 260, "ARCA")]
        ticker.domTicks = [SimpleNamespace(operation=0)]
        ticker.updateEvent.emit(ticker)
        await asyncio.sleep(0.02)

        # Advance clock before second listener joins; replay must preserve original observed_at & sequence.
        now_box[0] = datetime(2026, 12, 13, 15, 0, 3, tzinfo=timezone.utc)
        await adapter.stream_subscribe(ws2, req)  # type: ignore[arg-type]
        await asyncio.sleep(0.02)

        assert len(ib.req_calls) == 1
        assert ws2.sent[0]["sequence"] == ws1.sent[0]["sequence"] == 1
        assert ws2.sent[0]["observed_at"] == ws1.sent[0]["observed_at"] == "2026-12-13T15:00:00Z"

        # Unrelated/empty ticker update must not refresh observed_at or bump sequence.
        ticker.domTicks = []
        ticker.updateEvent.emit(ticker)
        await asyncio.sleep(0.02)
        assert len(ws1.sent) == 1 and len(ws2.sent) == 1

        # First listener leaves -> broker subscription remains active.
        await adapter.stream_unsubscribe(ws1, TwsStreamSubscribeRequest(action="unsubscribe", channel="depth", conid=123))  # type: ignore[arg-type]
        assert len(ib.cancelled) == 0

        # Second listener leaves -> exact contract cancelled once with isSmartDepth=True.
        await adapter.stream_unsubscribe(ws2, TwsStreamSubscribeRequest(action="unsubscribe", channel="depth", conid=123))  # type: ignore[arg-type]
        assert len(ib.cancelled) == 1
        assert ib.cancelled[0] == (ib.req_calls[0][0], True)
        assert adapter._streams._depth._producers == {}

    asyncio.run(_exercise())


def test_depth_reset_317_capacity_slow_socket_and_old_session_drop():
    from datetime import datetime, timezone
    from ib_async.objects import DOMLevel
    from services.tws_depth import DepthStreams

    mono_box = [1.0]
    ib = _DepthFakeIB()
    adapter = _make_depth_adapter(ib, connection_id="conn-A")
    adapter._streams._depth = DepthStreams(
        adapter, send_timeout_sec=0.05, clock=lambda: mono_box[0],
        utc_now=lambda: datetime(2026, 12, 13, 15, 1, 0, tzinfo=timezone.utc),
    )
    fast_ws, slow_ws = _WsStub(), _WsStub(slow=True)

    async def _exercise() -> None:
        req = TwsStreamSubscribeRequest(action="subscribe", channel="depth", conid=123)
        await adapter.stream_subscribe(fast_ws, req)  # type: ignore[arg-type]
        await adapter.stream_subscribe(slow_ws, req)  # type: ignore[arg-type]
        ticker = ib.tickers[123]
        rid = ib.wrapper.ticker2ReqId["mktDepth"][ticker]

        # First update emits immediately; second inside 100ms queues pending flush.
        ticker.domBids = [DOMLevel(100.0, 100, "ARCA")]
        ticker.domTicks = [SimpleNamespace(operation=0)]
        ticker.updateEvent.emit(ticker)
        mono_box[0] += 0.02
        ticker.domBids = [DOMLevel(100.0, 999, "ARCA")]
        ticker.updateEvent.emit(ticker)

        # 317 reset invalidates queued 999 frame and emits reset immediately.
        ticker.domBids = []
        ticker.domAsks = []
        ib.errorEvent.emit(rid, 317, "Market depth data has been RESET.", ticker.contract)
        # Empty post-317 update must be ignored.
        ticker.domTicks = [SimpleNamespace(operation=2)]
        ticker.updateEvent.emit(ticker)
        await asyncio.sleep(0.12)

        assert slow_ws.sent == []  # slow consumer timed out and was evicted
        assert any(e["depth_status"] == "reset" and e["error_code"] == 317 for e in fast_ws.sent)
        assert not any(any(b["size"] == 999 for b in e["bids"]) for e in fast_ws.sent)

        # Rebuild after 317 succeeds for remaining healthy listener.
        mono_box[0] += 0.2
        ticker.domBids = [DOMLevel(100.01, 300, "NSDQ")]
        ticker.domTicks = [SimpleNamespace(operation=0)]
        ticker.updateEvent.emit(ticker)
        await asyncio.sleep(0.03)
        assert fast_ws.sent[-1]["depth_status"] == "ready"
        assert fast_ws.sent[-1]["bids"][0]["size"] == 300.0

        # Old-session update after connection_id change is dropped.
        sent_before = len(fast_ws.sent)
        adapter._connection_id = "conn-B"
        mono_box[0] += 0.2
        ticker.domBids = [DOMLevel(100.05, 500, "NSDQ")]
        ticker.updateEvent.emit(ticker)
        await asyncio.sleep(0.03)
        assert len(fast_ws.sent) == sent_before
        adapter._streams._depth.reset()

    asyncio.run(_exercise())


def test_depth_rejects_non_smart_ambiguous_reqid_and_capacity_309():
    ib = _DepthFakeIB(register_req_id=False)
    adapter = _make_depth_adapter(ib)
    adapter._contract_metadata_cache[999] = _smart_meta(999, sec_type="OPT")
    ws = _WsStub()

    async def _exercise() -> None:
        # Option contract fails closed before calling reqMktDepth.
        await adapter.stream_subscribe(ws, TwsStreamSubscribeRequest(action="subscribe", channel="depth", conid=999))  # type: ignore[arg-type]
        assert len(ib.req_calls) == 0
        assert ws.sent[-1]["depth_status"] == "unavailable"

        # Missing reqId correlation fails closed and cancels subscription.
        await adapter.stream_subscribe(ws, TwsStreamSubscribeRequest(action="subscribe", channel="depth", conid=123))  # type: ignore[arg-type]
        assert len(ib.req_calls) == 1 and len(ib.cancelled) == 1
        assert ws.sent[-1]["depth_status"] == "unavailable"

        # Error 309 capacity limit maps cleanly.
        ib2 = _DepthFakeIB(register_req_id=True)
        adapter2 = _make_depth_adapter(ib2)
        ws2 = _WsStub()
        await adapter2.stream_subscribe(ws2, TwsStreamSubscribeRequest(action="subscribe", channel="depth", conid=123))  # type: ignore[arg-type]
        rid = ib2.wrapper.ticker2ReqId["mktDepth"][ib2.tickers[123]]
        ib2.errorEvent.emit(rid, 309, "Max number (3) of market depth requests has been reached", None)
        await asyncio.sleep(0.02)
        assert ws2.sent[-1]["depth_status"] == "unavailable"
        assert ws2.sent[-1]["error_code"] == 309
        assert "limit" in (ws2.sent[-1]["unavailable_reason"] or "").lower()
        adapter2.stream_cleanup(ws2)  # type: ignore[arg-type]

    asyncio.run(_exercise())


def test_depth_100hz_60s_coalescing_replay():
    from datetime import datetime, timezone
    from ib_async.objects import DOMLevel
    from services.tws_depth import DepthStreams

    mono_box = [1.0]
    ib = _DepthFakeIB()
    adapter = _make_depth_adapter(ib)
    adapter._streams._depth = DepthStreams(
        adapter, max_emit_hz=10.0, clock=lambda: mono_box[0],
        utc_now=lambda: datetime(2026, 12, 13, 15, 5, 0, tzinfo=timezone.utc),
    )
    ws = _WsStub()

    async def _exercise() -> None:
        await adapter.stream_subscribe(ws, TwsStreamSubscribeRequest(action="subscribe", channel="depth", conid=123))  # type: ignore[arg-type]
        ticker = ib.tickers[123]
        producer = adapter._streams._depth._producers[("conn-1", 123)]
        max_pending = 0
        total_updates = 6000  # 100 updates/s * 60 s
        for i in range(1, total_updates + 1):
            mono_box[0] = 1.0 + i * 0.01
            ticker.domBids = [DOMLevel(99.96, float(100 + i), "ARCA")]
            ticker.domAsks = [DOMLevel(99.98, float(200 + i), "NSDQ")]
            ticker.domTicks = [SimpleNamespace(operation=1)]
            ticker.updateEvent.emit(ticker)
            if producer.flush_handle is not None and (mono_box[0] - producer.last_emit_mono) >= 0.1:
                producer.flush_handle.cancel()
                adapter._streams._depth._flush_pending(producer)
            pending_count = sum(1 for slot in producer.consumers.values() if slot.pending is not None)
            if pending_count > max_pending:
                max_pending = pending_count
            if i % 10 == 0:
                await asyncio.sleep(0)
        if producer.flush_handle is not None:
            producer.flush_handle.cancel()
            adapter._streams._depth._flush_pending(producer)
        await asyncio.sleep(0.02)

        assert producer.sequence == total_updates
        assert len(ws.sent) <= 600  # <= 10 ordinary frames/s over 60 s
        assert max_pending <= 1
        assert ws.sent[-1]["bids"][0]["size"] == float(100 + total_updates)
        assert ws.sent[-1]["asks"][0]["size"] == float(200 + total_updates)
        adapter.stream_cleanup(ws)  # type: ignore[arg-type]
        assert adapter._streams._depth._producers == {}

    asyncio.run(_exercise())


def test_depth_filters_malformed_rows_and_quote_pool_sharing():
    from datetime import datetime, timezone
    from ib_async.objects import DOMLevel

    ib = _DepthFakeIB()
    mdt_calls: list[int] = []
    mkt_calls: list[object] = []
    ib.reqMarketDataType = lambda code: mdt_calls.append(code)  # type: ignore[attr-defined]
    ib.reqMktData = lambda contract, snapshot=False: mkt_calls.append(contract)  # type: ignore[attr-defined]
    adapter = _make_depth_adapter(ib)
    ws = _WsStub()

    async def _exercise() -> None:
        await adapter.stream_subscribe(ws, TwsStreamSubscribeRequest(action="subscribe", channel="depth", conid=123))  # type: ignore[arg-type]
        ticker = ib.tickers[123]
        ticker.domBids = [
            DOMLevel(float("nan"), 100, "ARCA"),
            DOMLevel(-5.0, 100, "ARCA"),
            DOMLevel(99.96, 0, "NSDQ"),
            DOMLevel(99.96, 450, "NSDQ"),
        ]
        ticker.domAsks = [DOMLevel(99.98, float("inf"), "ARCA"), DOMLevel(99.98, 260, "ARCA")]
        ticker.domTicks = [SimpleNamespace(operation=0)]
        ticker.updateEvent.emit(ticker)
        await asyncio.sleep(0.02)

        assert ws.sent[0]["bids"] == [{"price": 99.96, "size": 450.0, "market_maker": "NSDQ"}]
        assert ws.sent[0]["asks"] == [{"price": 99.98, "size": 260.0, "market_maker": "ARCA"}]

        # Warm pool quote is reused by subscribe_quote without opening a second reqMktData or flipping MDT.
        pool_ticker = SimpleNamespace(
            updateEvent=_CallableEvent(), last=99.97, bid=99.96, ask=99.98,
            bidSize=450, askSize=260, high=101.0, low=99.0, volume=10000,
            marketDataType=3, time=datetime.now(timezone.utc),
        )
        adapter._quote_pool._entitlement_mdt = 4
        adapter._quote_pool._entries[123] = SimpleNamespace(
            contract=ib.req_calls[0][0], ticker=pool_ticker, captured_errors=[],
            discovery_owners=set(), created_by_discovery=False, subscribers=set(),
            observed_ns=1, book_observed_ns=1, observed_utc=datetime.now(timezone.utc),
            book_observed_utc=datetime.now(timezone.utc),
        )
        adapter._quote_pool.get_warm = lambda cid, max_age_sec=5.0: SimpleNamespace(  # type: ignore[method-assign]
            last=99.97, bid=99.96, ask=99.98, bid_size=450.0, ask_size=260.0,
            high=101.0, low=99.0, volume=10000.0, market_data_type="delayed",
            unavailable_reason=None, received_at=datetime.now(timezone.utc),
            age_seconds=0.1, freshness="fresh", entry_data_eligible=True,
        )
        await adapter.stream_subscribe(ws, TwsStreamSubscribeRequest(action="subscribe", channel="quote", conid=123))  # type: ignore[arg-type]
        assert len(adapter._quote_pool._entries[123].subscribers) == 1
        assert 123 not in adapter._quote_streams
        assert mdt_calls == []
        assert mkt_calls == []
        assert ws.sent[-1]["type"] == "tws_quote" and ws.sent[-1]["entitlement"] == "delayed"
        adapter.stream_cleanup(ws)  # type: ignore[arg-type]
        assert not adapter._quote_pool._entries[123].subscribers
        assert not adapter._streams._depth._quotes

    asyncio.run(_exercise())


def test_depth_quotes_obey_reserve_share_one_line_and_release_only_on_last_reader():
    from tests.test_tws_quote_pool import _FakeIB

    ib, quotes = _DepthFakeIB(), _FakeIB()
    ib.reqMktData = quotes.reqMktData
    ib.cancelMktData = quotes.cancelMktData
    ib.reqMarketDataType = quotes.reqMarketDataType
    adapter = _make_depth_adapter(ib)
    pool = adapter._quote_pool
    pool._entitlement_mdt = 4
    first, second = _WsStub(), _WsStub()

    async def subscribe(ws):
        for channel in ("depth", "quote"):
            await adapter.stream_subscribe(ws, TwsStreamSubscribeRequest(action="subscribe", channel=channel, conid=123))

    async def run():
        pool._max_lines = 10
        await subscribe(first)
        assert not quotes.subscribed and not adapter._quote_streams
        adapter.stream_cleanup(first)
        pool._max_lines = 11
        await subscribe(first)
        await subscribe(second)
        await asyncio.sleep(0.04)
        assert quotes.subscribed == [123] and not quotes.mdt_calls
        assert all(ws.sent[-1]["type"] == "tws_quote" and ws.sent[-1]["bid"] == 104.99 for ws in (first, second))
        adapter.stream_cleanup(first)
        assert not quotes.canceled
        adapter.stream_cleanup(second)
        assert quotes.canceled == [123]
        assert not pool._entries and not adapter._streams._depth._quotes
    asyncio.run(run())


class _StreamAdapterStub:
    def __init__(self) -> None:
        self.cleaned_up = False
        self.last_request: dict[str, object] | None = None

    def is_connected(self) -> bool:
        return False

    def stream_register_socket(self, websocket) -> None:
        return None

    async def stream_subscribe(self, websocket, req) -> None:
        self.last_request = {"action": req.action, "channel": req.channel, "conid": req.conid, "timeframe": req.timeframe}

    async def stream_unsubscribe(self, websocket, req) -> None:
        self.last_request = {"action": req.action, "channel": req.channel, "conid": req.conid, "timeframe": req.timeframe}

    def stream_cleanup(self, websocket) -> None:
        self.cleaned_up = True


def test_tws_stream_sends_initial_status_typed_error_and_cleans_up():
    app = FastAPI()
    adapter = _StreamAdapterStub()
    app.state.tws_adapter = adapter
    app.include_router(tws_stream_router)

    with TestClient(app) as client:
        with client.websocket_connect("/broker/ws") as websocket:
            assert websocket.receive_json() == {
                "type": "tws_stream_status",
                "connected": False,
            }

            websocket.send_text("{bad json")
            error = websocket.receive_json()
            assert error["type"] == "tws_stream_error"
            assert isinstance(error["message"], str)

    assert adapter.cleaned_up is True

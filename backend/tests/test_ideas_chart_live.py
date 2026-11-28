import asyncio
from contextlib import aclosing
from datetime import datetime, timezone
from types import SimpleNamespace

from eventkit import Event
from fastapi.testclient import TestClient
import pytest

from main import app
from services.ideas_chart_live import chart_updates
from services.tws_market_reads import TwsMarketReads


def at(hour, minute=0, second=0):
    return datetime(2026, 11, 25, hour, minute, second, tzinfo=timezone.utc)


def bar(stamp, close):
    return {"t": int(stamp.timestamp()) * 1000, "o": close, "h": close, "l": close, "c": close, "v": 10}


class Feed:
    def __init__(self):
        self.now = at(14, 31, 30)
        self.opened = False
        self.stopped = False

    def clock(self):
        return self.now

    async def watch_chart_bars(self, conid, *, duration, bar_size):
        assert (conid, duration, bar_size) == (7, "3 D", "1 min")
        self.opened = True
        try:
            yield [bar(at(14, 29), 90), bar(at(14, 31), 100)]
            self.now = at(14, 31, 40)
            yield [bar(at(14, 31), 101)]
            self.now = at(14, 32, 3)
            yield [bar(at(14, 31), 101), bar(at(14, 32), 102)]
        finally:
            self.stopped = True


async def test_chart_candle_revises_then_rolls_over():
    feed = Feed()
    records = [event async for event in chart_updates(feed, 7, "1min", clock=feed.clock)]
    assert [(event["candle"]["close"], event["complete"]) for event in records[:-1]] == [
        (100, False), (101, False), (101, True), (102, False),
    ]
    assert records[0]["candle"]["time"] == records[1]["candle"]["time"]
    assert records[-1]["state"] == "unavailable"
    assert feed.opened and feed.stopped


async def test_market_closed_waits_until_next_open_without_broker_subscription():
    feed = Feed()
    feed.now = at(21, 1)
    records = [event async for event in chart_updates(feed, 7, "1min", clock=feed.clock)]
    assert records == [{"type": "status", "conid": 7, "timeframe": "1min", "state": "closed",
                        "retryAt": int(datetime(2026, 11, 27, 14, 30, tzinfo=timezone.utc).timestamp()) * 1000}]
    assert not feed.opened


async def test_closing_stream_releases_broker_reader():
    feed = Feed()
    async with aclosing(chart_updates(feed, 7, "1min", clock=feed.clock)) as events:
        await anext(events)
    assert feed.stopped


class FakeIB:
    def __init__(self):
        self.disconnectedEvent = Event()
        self.errorEvent = Event()
        self.requests = {}
        self.subscriptions = {}
        self.cancelled = []
        self.started = asyncio.Event()
        self.wrapper = SimpleNamespace(startReq=self.start, startSubscription=self.subscribe,
                                       _endReq=self.end_request, endSubscription=self.end_subscription)
        self.client = SimpleNamespace(getReqId=lambda: 13, reqHistoricalData=self.request,
                                      cancelHistoricalData=self.cancelled.append)

    def start(self, request_id, _contract, *, container):
        future = asyncio.get_running_loop().create_future()
        self.requests[request_id] = future
        return future

    def subscribe(self, request_id, bars, _contract):
        self.subscriptions[request_id] = bars

    def request(self, request_id, _contract, end, duration, size, what, rth, fmt, push, _options):
        assert (request_id, end, duration, size, what, rth, fmt, push) == (13, "", "3 D", "1 min", "TRADES", True, 2, True)
        self.started.set()

    def end_request(self, request_id):
        self.requests.pop(request_id, None)

    def end_subscription(self, bars):
        self.subscriptions.pop(bars.reqId, None)

    def isConnected(self):
        return True


async def test_aborting_during_initial_broker_request_releases_subscription():
    ib = FakeIB()
    reads = TwsMarketReads(SimpleNamespace(_ib=ib, _data_semaphore=asyncio.Semaphore(1),
                                           _require_data_connection=lambda: None))

    async def contract(_conid):
        return {"secType": "STK", "currency": "USD"}

    reads.contract_metadata = contract
    stream = reads.watch_chart_bars(7, duration="3 D", bar_size="1 min")
    pending = asyncio.create_task(anext(stream))
    await ib.started.wait()
    pending.cancel()
    with pytest.raises(asyncio.CancelledError):
        await pending
    assert ib.cancelled == [13]
    assert not ib.requests and not ib.subscriptions
    assert len(ib.disconnectedEvent) == len(ib.errorEvent) == 0


def test_chart_stream_requires_a_desktop_session():
    assert TestClient(app).get("/engine/chart/7/stream?timeframe=1min").status_code == 401

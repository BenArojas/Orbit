"""Unit tests for TwsQuotePool LRU management, warm hits, and fast first-tick exit."""
import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace as NS

from services.tws_quote_pool import TwsQuotePool


class _Evt:
    def __init__(self) -> None:
        self._h: list = []

    def __iadd__(self, fn):
        self._h.append(fn)
        return self

    def __isub__(self, fn):
        self._h = [h for h in self._h if h is not fn]
        return self

    def emit(self, *args):
        for h in list(self._h):
            h(*args)


class _FakeIB:
    def __init__(self) -> None:
        self.errorEvent = _Evt()
        self.subscribed: list[int] = []
        self.canceled: list[int] = []
        self.mdt_calls: list[int] = []

    def isConnected(self) -> bool:
        return True

    def reqMarketDataType(self, code: int) -> None:
        self.mdt_calls.append(code)

    def reqMktData(self, contract, snapshot=False):
        assert snapshot is False
        self.subscribed.append(contract.conId)
        ticker = NS(
            contract=contract, marketDataType=1, last=105.0, close=104.0, open=104.5,
            high=106.0, low=103.5, bid=104.99, ask=105.01, bidSize=100.0, askSize=100.0,
            volume=5000.0, time=datetime.now(timezone.utc), modelGreeks=None, updateEvent=_Evt(),
        )

        async def _deliver():
            await asyncio.sleep(0.01)
            ticker.updateEvent.emit(ticker)

        asyncio.get_running_loop().create_task(_deliver())
        return ticker

    def cancelMktData(self, contract) -> None:
        self.canceled.append(contract.conId)


async def test_stream_and_snapshot_share_line_until_pool_reset():
    from services.tws_broker_adapter import TwsBrokerAdapter

    adapter = TwsBrokerAdapter()
    ib = adapter._ib = _FakeIB()
    pool = adapter._quote_pool
    await pool.probe_entitlement()
    await pool.get_quote(1)
    await adapter.subscribe_quote(None, 1)
    assert ib.subscribed == [1]
    assert pool._entries[1].pins
    adapter.unsubscribe_quote(None, 1)
    assert not pool._entries[1].pins and not ib.canceled
    pool.reset()
    assert ib.canceled == [1]


async def test_cold_snapshot_waits_for_split_book_and_option_ticks():
    ib = _FakeIB()
    pool = TwsQuotePool(NS(_ib=ib))
    entry = pool._ensure_entry(123)
    entry.contract.secType = "OPT"
    ticker = entry.ticker
    ticker.ask = None
    read = asyncio.create_task(pool.get_quote(123))
    await asyncio.sleep(0)
    ticker.updateEvent.emit(ticker)
    await asyncio.sleep(0.02)
    assert not read.done()
    ticker.ask = 105.01
    ticker.updateEvent.emit(ticker)
    await asyncio.sleep(0)
    assert not read.done()
    ticker.modelGreeks = NS(impliedVol=0.3)
    ticker.updateEvent.emit(ticker)
    quote = await read
    assert quote.entry_data_eligible and quote.greeks["impliedVol"] == 0.3
    pool.reset()


async def test_quote_pool_warms_and_serves_from_ram_with_lru_eviction():
    ib = _FakeIB()
    adapter = NS(_ib=ib, _require_data_connection=lambda: None)
    pool = TwsQuotePool(adapter, max_lines=2)
    await pool.probe_entitlement()
    assert pool.is_active()

    pool.pin(1, owner="plan:p1")
    q1 = await pool.get_quote(1)
    assert q1.last == 105.0 and q1.entry_data_eligible is True
    assert ib.subscribed == [1]

    # Second read hits warm RAM with zero new subscriptions
    q1_warm = await pool.get_quote(1)
    assert q1_warm.last == 105.0 and ib.subscribed == [1]

    # Add unpinned conid 2, then conid 3 -> evicts unpinned 2, preserves pinned 1
    await pool.get_quote(2)
    await pool.get_quote(3)
    assert 2 in ib.canceled and 1 not in ib.canceled
    pool.reset()
    assert 1 in ib.canceled and 3 in ib.canceled


async def test_last_trade_only_tick_does_not_refresh_stale_bid_ask():
    from datetime import timedelta
    ib = _FakeIB()
    adapter = NS(_ib=ib, _require_data_connection=lambda: None)
    pool = TwsQuotePool(adapter, max_lines=5)
    await pool.probe_entitlement()
    q = await pool.get_quote(10)
    assert q.entry_data_eligible is True

    # Age the bid/ask timestamp by 30s and emit a last-trade-only tick (tickType=4)
    entry = pool._entries[10]
    stale = datetime.now(timezone.utc) - timedelta(seconds=30)
    entry.book_observed_utc = stale
    entry.book_observed_ns -= int(30e9)
    entry.ticker.last = 106.0
    entry.ticker.ticks = [NS(tickType=4)]
    entry.ticker.updateEvent.emit(entry.ticker)

    assert entry.book_observed_utc == stale
    assert pool.get_warm(10) is None  # Stale book cannot be served warm!
    pool.reset()


async def test_pool_enforces_hard_cap_even_when_all_entries_pinned():
    ib = _FakeIB()
    adapter = NS(_ib=ib, _require_data_connection=lambda: None)
    pool = TwsQuotePool(adapter, max_lines=2)
    await pool.probe_entitlement()
    pool.pin(1, owner="a")
    pool.pin(2, owner="b")
    await pool.get_quote(3)
    assert len(pool._entries) == 2 and 1 in ib.canceled
    pool.reset()


async def test_discovery_quote_admission_respects_reserve_cap_pins_and_cleanup():
    ib = _FakeIB()
    adapter = NS(_ib=ib, _require_data_connection=lambda: None)
    pool = TwsQuotePool(adapter, max_lines=14)
    await pool.probe_entitlement()

    # Pin 1 existing stock line; discovery reuses it without taking ownership
    pool.pin(1, owner="chart:1")
    await pool.get_quote(1)
    assert pool.try_discovery_quote(1, {"secType": "STK"}, "disc") is not None
    assert pool._entries[1].created_by_discovery is False

    # Reject option contracts unconditionally
    assert pool.try_discovery_quote(99, {"secType": "OPT"}, "disc") is None
    assert 99 not in pool._entries

    # With max_lines=14, min_free_reserve=10, and 1 pinned entry, only 3 spare lines can be admitted
    for cid in (10, 11, 12, 13):
        pool.try_discovery_quote(cid, {"secType": "STK"}, "disc")
    assert {10, 11, 12}.issubset(pool._entries.keys())
    assert 13 not in pool._entries
    assert 1 not in ib.canceled  # Never evicts pinned entry!

    # If a trader pins a discovery-created line, release_discovery must preserve it
    pool.pin(10, owner="plan:p1")
    pool.release_discovery("disc")
    assert 1 in pool._entries and 10 in pool._entries
    assert 11 not in pool._entries and 12 not in pool._entries
    pool.reset()


async def test_visible_quotes_take_priority_without_eviction_of_pins_or_overflow():
    ib = _FakeIB()
    pool = TwsQuotePool(NS(_ib=ib, _require_data_connection=lambda: None), max_lines=17)
    await pool.probe_entitlement()
    pool.pin(1, owner="chart")
    for cid in range(10, 16):
        pool.try_discovery_quote(cid, {"secType": "STK"}, "scan")
    retained = pool._entries[12]
    lease = retained.lease
    visible = {cid: {"secType": "STK"} for cid in range(12, 18)}
    pool.prioritize_visible_quotes(visible, "scan")
    assert set(pool._entries) == {1, *visible}
    assert pool._entries[12] is retained and lease.cancelled()
    pool.try_discovery_quote(18, {"secType": "STK"}, "scan")
    assert set(pool._entries) == {1, *visible}
    pool._expire_discovery(12, retained)
    assert 12 not in pool._entries and 1 not in ib.canceled
    pool.reset()


async def test_discovery_lease_releases_unused_lines_without_canceling_replacements_or_pins():
    ib = _FakeIB()
    pool = TwsQuotePool(NS(_ib=ib, _require_data_connection=lambda: None), max_lines=16)
    await pool.probe_entitlement()
    pool.try_discovery_quote(100, {"secType": "STK"}, "scan")
    old = pool._entries[100]
    pool._expire_discovery(100, old)
    assert 100 not in pool._entries
    pool.try_discovery_quote(100, {"secType": "STK"}, "scan")
    current = pool._entries[100]
    pool._expire_discovery(100, old)
    assert pool._entries[100] is current
    pool.pin(100, owner="plan:1")
    pool._expire_discovery(100, current)
    assert pool._entries[100] is current
    pool.reset()

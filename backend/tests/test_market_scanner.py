"""Unit and fake-clock regression tests for IBKR live market scanner snapshots."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from models.market_scanner import BoardRequest, ScannerHygieneFilters
from services.tws_market_scanner import TwsMarketScanner, list_scanner_presets


class FakeEvent:
    def __init__(self) -> None:
        self._handlers = []

    def __iadd__(self, fn):
        self._handlers.append(fn)
        return self

    def __isub__(self, fn):
        if fn in self._handlers:
            self._handlers.remove(fn)
        return self

    def emit(self) -> None:
        for fn in list(self._handlers):
            fn()


class FakeScanList(list):
    def __init__(self, items):
        super().__init__(items)
        self.updateEvent = FakeEvent()


class FakeClock:
    def __init__(self) -> None:
        self.mono_sec = 100.0
        self.utc = datetime(2026, 12, 13, 15, 24, 15, tzinfo=timezone.utc)
        self.slept: list[float] = []

    def mono(self) -> float:
        return self.mono_sec

    def now_utc(self) -> datetime:
        return self.utc

    def advance(self, seconds: float) -> None:
        self.mono_sec += seconds
        self.utc += timedelta(seconds=seconds)

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.advance(seconds)


def _make_item(rank: int, conid: int, symbol: str, name: str = "Test Corp"):
    contract = SimpleNamespace(conId=conid, symbol=symbol)
    details = SimpleNamespace(contract=contract, longName=name)
    return SimpleNamespace(rank=rank, contractDetails=details, distance="4.2%")


def _make_adapter(scan_items, quotes_by_conid=None, connected=True, connection_id="conn-1", req_side_effect=None):
    canceled = []
    req_mock = MagicMock(
        side_effect=req_side_effect if req_side_effect is not None else (lambda *_a, **_kw: FakeScanList(scan_items))
    )
    ib = SimpleNamespace(
        reqScannerSubscription=req_mock,
        cancelScannerSubscription=MagicMock(side_effect=lambda sub: canceled.append(sub)),
    )
    quotes = quotes_by_conid or {}
    pool = SimpleNamespace(get_warm=lambda cid, max_age_sec=60.0: quotes.get(cid))
    state = {"connected": connected, "connection_id": connection_id}
    adapter = SimpleNamespace(
        _ib=ib,
        _quote_pool=pool,
        _connection_id=connection_id,
        is_connected=lambda: state["connected"],
        set_connected=lambda val, cid=None: (
            state.__setitem__("connected", val),
            setattr(adapter, "_connection_id", cid if cid is not None else adapter._connection_id),
        ),
    )
    return adapter, canceled


def test_list_scanner_presets_covers_all_five_curated_presets():
    presets = list_scanner_presets()
    ids = [p.id for p in presets]
    assert ids == [
        "top_gainers",
        "unusual_volume",
        "gapping_up_3pct",
        "near_52w_highs",
        "high_option_activity",
    ]
    assert all(p.location_code == "STK.US.MAJOR" and p.instrument == "STK" for p in presets)


@pytest.mark.asyncio
async def test_scanner_applies_hygiene_keeps_session_turnover_distinct_and_cancels_sub():
    clock = FakeClock()
    items = [
        _make_item(0, 101, "NVDA", "NVIDIA"),
        _make_item(1, 102, "PENNY", "Penny Co"),
        _make_item(2, 103, "ILLIQ", "Low Vol Co"),
    ]
    quotes = {
        101: SimpleNamespace(last=120.0, close=115.0, open=119.0, high=122.0, low=118.0, volume=2_000_000),
        102: SimpleNamespace(last=2.0, close=1.8, open=1.9, high=2.1, low=1.8, volume=5_000_000),
        103: SimpleNamespace(last=20.0, close=19.8, open=19.9, high=20.05, low=19.95, volume=10_000),
    }
    adapter, canceled = _make_adapter(items, quotes)
    scanner = TwsMarketScanner(adapter, mono=clock.mono, now_utc=clock.now_utc, sleep_fn=clock.sleep)
    filters = ScannerHygieneFilters(min_price=5.0, min_avg_dollar_volume=5_000_000, min_daily_swing_pct=1.5)

    res = await scanner.run_preset("top_gainers", filters)
    assert [r.symbol for r in res.items] == ["NVDA"]
    assert res.items[0].avg_dollar_volume is None
    assert res.items[0].session_dollar_volume == 240_000_000.0
    assert res.items[0].filter_state == "unverified"
    assert res.unverified_count == 1
    assert res.filtered_out_count == 2
    assert len(canceled) == 1
    assert len(scanner._active_subs) == 0

    clock.advance(5.0)
    res2 = await scanner.run_preset("top_gainers", filters)
    assert res2.cached is True
    assert res2.as_of == res.as_of
    assert adapter._ib.reqScannerSubscription.call_count == 1


@pytest.mark.asyncio
async def test_eight_concurrent_board_reads_share_one_sub_and_one_source_timestamp():
    clock = FakeClock()
    items = [_make_item(i, 1000 + i, f"SYM{i}") for i in range(25)]
    pending_list = FakeScanList([])

    def req_sub(*_args, **_kwargs):
        return pending_list

    adapter, canceled = _make_adapter(items, req_side_effect=req_sub)
    scanner = TwsMarketScanner(adapter, mono=clock.mono, now_utc=clock.now_utc, sleep_fn=clock.sleep)
    req = BoardRequest(preset_id="top_gainers", filters=ScannerHygieneFilters())

    tasks = [asyncio.create_task(scanner.board(req)) for _ in range(8)]
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert adapter._ib.reqScannerSubscription.call_count == 1

    clock.advance(0.4)
    pending_list.extend(items)
    pending_list.updateEvent.emit()
    results = await asyncio.gather(*tasks)

    assert adapter._ib.reqScannerSubscription.call_count == 1
    assert len(canceled) == 1
    assert len(scanner._active_subs) == 0
    assert len({r.source_as_of for r in results}) == 1
    assert all(r.state == "fresh" and len(r.rows) == 25 for r in results)

    # Cached follow-up preserves source_as_of while advancing served_at
    clock.advance(3.0)
    cached_res = await scanner.board(req)
    assert cached_res.cached is True
    assert cached_res.source_as_of == results[0].source_as_of
    assert cached_res.served_at != cached_res.source_as_of


@pytest.mark.asyncio
async def test_missing_warm_quotes_never_verify_legacy_rows():
    clock = FakeClock()
    items = [_make_item(i, 2000 + i, f"NQ{i}") for i in range(25)]
    adapter, _ = _make_adapter(items, quotes_by_conid={})
    scanner = TwsMarketScanner(adapter, mono=clock.mono, now_utc=clock.now_utc, sleep_fn=clock.sleep)

    res = await scanner.run_preset("top_gainers", ScannerHygieneFilters())
    assert len(res.items) == 25
    assert res.unverified_count == 25
    assert all(r.filter_state == "unverified" and r.avg_dollar_volume is None and r.last_price is None for r in res.items)


@pytest.mark.asyncio
async def test_disconnect_and_cancel_all_invalidates_cache_and_blocks_stale_reads():
    clock = FakeClock()
    items = [_make_item(i, 3000 + i, f"DC{i}") for i in range(5)]
    adapter, _ = _make_adapter(items, connection_id="conn-a")
    scanner = TwsMarketScanner(adapter, mono=clock.mono, now_utc=clock.now_utc, sleep_fn=clock.sleep)
    req = BoardRequest(preset_id="top_gainers")

    first = await scanner.board(req)
    assert first.state == "fresh" and len(first.rows) == 5

    scanner.cancel_all()
    adapter.set_connected(False)
    after_dc = await scanner.board(req)
    assert after_dc.state == "disconnected"
    assert after_dc.rows == []
    assert after_dc.cached is False

    # Reconnect with new connection_id must not see old cache
    adapter.set_connected(True, "conn-b")
    reconnected = await scanner.board(req)
    assert reconnected.state == "fresh"
    assert reconnected.connection_id == "conn-b"
    assert reconnected.cached is False
    assert adapter._ib.reqScannerSubscription.call_count == 2


@pytest.mark.asyncio
async def test_late_response_after_reconnect_cannot_populate_new_generation():
    clock = FakeClock()
    old_list = FakeScanList([])
    new_list = FakeScanList([_make_item(0, 999, "NEW1")])
    calls = {"n": 0}

    def req_sub(*_args, **_kwargs):
        calls["n"] += 1
        return old_list if calls["n"] == 1 else new_list

    adapter, canceled = _make_adapter([], connection_id="conn-old", req_side_effect=req_sub)
    scanner = TwsMarketScanner(adapter, mono=clock.mono, now_utc=clock.now_utc, sleep_fn=clock.sleep)
    req = BoardRequest(preset_id="top_gainers")

    old_task = asyncio.create_task(scanner.board(req))
    await asyncio.sleep(0)
    await asyncio.sleep(0)

    scanner.cancel_all()
    adapter.set_connected(True, "conn-new")
    old_list.append(_make_item(0, 111, "OLD1"))
    old_list.updateEvent.emit()
    old_res = await old_task
    assert old_res.state == "disconnected"
    assert old_res.rows == []

    new_res = await scanner.board(req)
    assert new_res.connection_id == "conn-new"
    assert [r.symbol for r in new_res.rows] == ["NEW1"]
    assert len(canceled) == 2
    assert len(scanner._active_subs) == 0


@pytest.mark.asyncio
async def test_caller_cancellation_only_cancels_sub_when_last_subscriber_leaves():
    clock = FakeClock()
    pending_list = FakeScanList([])
    adapter, canceled = _make_adapter([], req_side_effect=lambda *_a, **_kw: pending_list)
    scanner = TwsMarketScanner(adapter, mono=clock.mono, now_utc=clock.now_utc, sleep_fn=clock.sleep)
    req = BoardRequest(preset_id="unusual_volume")

    t1 = asyncio.create_task(scanner.board(req))
    t2 = asyncio.create_task(scanner.board(req))
    await asyncio.sleep(0)
    await asyncio.sleep(0)

    t1.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t1
    assert len(canceled) == 0

    t2.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t2
    await asyncio.sleep(0)
    assert len(canceled) == 1
    assert len(scanner._active_subs) == 0


@pytest.mark.asyncio
async def test_timeout_with_zero_rows_returns_unavailable_and_does_not_cache():
    clock = FakeClock()
    adapter, canceled = _make_adapter([], req_side_effect=lambda *_a, **_kw: FakeScanList([]))
    scanner = TwsMarketScanner(
        adapter, mono=clock.mono, now_utc=clock.now_utc, sleep_fn=clock.sleep, wait_timeout_sec=0.01
    )
    req = BoardRequest(preset_id="near_52w_highs")

    res = await scanner.board(req)
    assert res.state == "unavailable"
    assert res.rows == []
    assert len(canceled) == 1
    assert len(scanner._active_subs) == 0

    # Retry is not served from cache and honors pacing spacing
    res2 = await scanner.board(req)
    assert res2.cached is False
    assert adapter._ib.reqScannerSubscription.call_count == 2
    assert len(clock.slept) >= 1


@pytest.mark.asyncio
async def test_scanner_disconnected_returns_honest_note():
    adapter, _ = _make_adapter([], connected=False)
    scanner = TwsMarketScanner(adapter)
    res = await scanner.run_preset("unusual_volume", ScannerHygieneFilters())
    assert res.items == []
    assert res.note and "Connect" in res.note


async def test_cached_membership_preserves_distinct_local_filter_contexts():
    adapter, _ = _make_adapter([_make_item(0, 101, "NVDA")], connection_id="c")
    scanner = TwsMarketScanner(adapter)
    first, second, repeat = [
        await scanner.board(BoardRequest(filters=ScannerHygieneFilters(min_avg_dollar_volume=minimum)))
        for minimum in (1000, 2000, 2000)
    ]
    assert adapter._ib.reqScannerSubscription.call_count == 1
    assert second.cached and first.source_as_of == second.source_as_of
    assert first.snapshot_id != second.snapshot_id == repeat.snapshot_id
    assert scanner.get_snapshot("c", first.snapshot_id).filters.min_avg_dollar_volume == 1000
    assert scanner.get_snapshot("c", second.snapshot_id).filters.min_avg_dollar_volume == 2000

"""Unit tests for Track 4 whole-market live IBKR scanner."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from models.market_scanner import ScannerHygieneFilters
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


class FakeScanList(list):
    def __init__(self, items):
        super().__init__(items)
        self.updateEvent = FakeEvent()


def _make_item(rank: int, conid: int, symbol: str, name: str = "Test Corp"):
    contract = SimpleNamespace(conId=conid, symbol=symbol)
    details = SimpleNamespace(contract=contract, longName=name)
    return SimpleNamespace(rank=rank, contractDetails=details, distance="4.2%")


def _make_adapter(scan_items, quotes_by_conid=None, connected=True):
    canceled = []
    ib = SimpleNamespace(
        reqScannerSubscription=MagicMock(return_value=FakeScanList(scan_items)),
        cancelScannerSubscription=MagicMock(side_effect=lambda sub: canceled.append(sub)),
    )
    quotes = quotes_by_conid or {}
    pool = SimpleNamespace(get_warm=lambda cid, max_age_sec=60.0: quotes.get(cid))
    adapter = SimpleNamespace(
        _ib=ib,
        _quote_pool=pool,
        is_connected=lambda: connected,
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
async def test_scanner_applies_liquidity_hygiene_and_cancels_subscription():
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
    scanner = TwsMarketScanner(adapter)
    filters = ScannerHygieneFilters(min_price=5.0, min_avg_dollar_volume=5_000_000, min_daily_swing_pct=1.5)

    res = await scanner.run_preset("top_gainers", filters)
    assert [r.symbol for r in res.items] == ["NVDA"]
    assert res.filtered_out_count == 2
    assert len(canceled) == 1
    assert len(scanner._active_subs) == 0

    # Second call within TTL hits cache without issuing another IBKR subscription
    res2 = await scanner.run_preset("top_gainers", filters)
    assert res2.cached is True
    assert adapter._ib.reqScannerSubscription.call_count == 1


@pytest.mark.asyncio
async def test_scanner_disconnected_returns_honest_note():
    adapter, _ = _make_adapter([], connected=False)
    scanner = TwsMarketScanner(adapter)
    res = await scanner.run_preset("unusual_volume", ScannerHygieneFilters())
    assert res.items == []
    assert res.note and "Connect" in res.note

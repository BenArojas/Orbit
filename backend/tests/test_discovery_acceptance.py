"""Slice 4 acceptance tests: 10-minute fake-clock load gate, market truth, and warm/cold latency."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from models.discovery import EvidenceRequest
from models.market_scanner import BoardRequest, ScannerHygieneFilters
from models.plan_engine import PlaybookSettings
from services.discovery_budget import DiscoveryBudget, DiscoveryBudgetExhausted
from services.discovery_evidence import DiscoveryEvidenceService
from services.tws_market_scanner import TwsMarketScanner
from services.tws_quote_pool import TwsQuotePool
from tests.test_discovery import _make_daily_bars
from tests.test_market_scanner import FakeClock, FakeScanList, _make_adapter, _make_item
from tests.test_tws_quote_pool import _FakeIB


@pytest.mark.asyncio
async def test_ten_minute_load_gate_respects_all_budgets_and_pin_protection():
    clock = FakeClock()
    scan_calls = 0

    def req_sub(*_args, **_kwargs):
        nonlocal scan_calls
        scan_calls += 1
        # Simulate slight churn on every 5th cycle
        offset = (scan_calls // 5) % 5
        return FakeScanList([_make_item(i, 5000 + i + offset, f"S{i + offset}") for i in range(25)])

    adapter, canceled = _make_adapter([], connection_id="conn-load", req_side_effect=req_sub)
    scanner = TwsMarketScanner(adapter, mono=clock.mono, now_utc=clock.now_utc, sleep_fn=clock.sleep)
    budget = DiscoveryBudget(
        max_concurrency=2,
        max_history_per_window=30,
        history_window_sec=60.0,
        mono=clock.mono,
    )
    adapter._market_scanner = scanner
    adapter._discovery_budget = budget

    # Quote pool with all 12 lines pinned -> discovery must admit 0 new lines and evict 0 pins
    ib = _FakeIB()
    pool_adapter = SimpleNamespace(_ib=ib, _require_data_connection=lambda: None)
    pool = TwsQuotePool(pool_adapter, max_lines=12)
    await pool.probe_entitlement()
    for cid in range(1, 13):
        pool.pin(cid, owner=f"plan:{cid}")
    assert pool.try_discovery_quote(9999, {"secType": "STK"}, "disc") is None
    assert len(ib.canceled) == 0
    assert len(pool._entries) == 12
    pool.reset()

    # 10 minutes (600s) of 20s cycles => 30 nominal source starts in [0, 600)
    req = BoardRequest(preset_id="top_gainers", filters=ScannerHygieneFilters())
    for cycle in range(30):
        snap = await scanner.board(req)
        assert snap.state == "fresh"
        assert len(snap.rows) == 25
        assert len(scanner._active_subs) == 0
        # Exercise bounded history work on each cycle without exceeding rolling 30/60s cap
        try:
            await budget.run(f"hist:{cycle}", lambda: asyncio.sleep(0), is_history=True)
        except DiscoveryBudgetExhausted:
            pass
        clock.advance(20.0)

    assert scan_calls == 30
    assert len(canceled) == 30
    assert budget.metrics["max_active"] <= 2
    assert len(scanner._cache) <= 16

    # Hard stop on disconnect
    scanner.cancel_all()
    budget.invalidate()
    adapter.set_connected(False)
    dc_snap = await scanner.board(req)
    assert dc_snap.state == "disconnected" and dc_snap.rows == []


@pytest.mark.asyncio
async def test_market_truth_posture_and_settings_revision_invalidates_evidence_cache():
    now = datetime(2026, 12, 13, 16, 0, tzinfo=timezone.utc)
    items = [_make_item(0, 101, "NVDA", "NVIDIA")]
    adapter, _ = _make_adapter(items, connection_id="conn-rev")
    adapter._market_scanner = TwsMarketScanner(adapter)
    adapter._discovery_budget = DiscoveryBudget()
    adapter._quote_pool = SimpleNamespace(
        get_warm=lambda cid, max_age_sec=5.0: None,
        get_warm_with_meta=lambda cid, max_age_sec=5.0: (None, None, False),
        try_discovery_quote=lambda cid, meta, owner: None,
        release_discovery=lambda owner: None,
    )

    board = await adapter._market_scanner.board(BoardRequest(preset_id="top_gainers"))
    daily_bars = _make_daily_bars(40, base_close=100.0, volume=100_000.0)
    history_mock = AsyncMock(return_value={"data": daily_bars, "coverage": {"ath_status": "unknown"}})
    data = SimpleNamespace(
        history=history_mock,
        contract_info=AsyncMock(return_value={"symbol": "NVDA", "sector_etf": None}),
    )
    rs = SimpleNamespace(get_snapshot=lambda: SimpleNamespace(status="unavailable", as_of=None, items=[]))
    posture_state = {"val": "selective"}
    assessment = SimpleNamespace(get_assessment=AsyncMock(side_effect=lambda: SimpleNamespace(posture=posture_state["val"])))
    settings_state = {"json": PlaybookSettings().model_dump_json()}
    db = SimpleNamespace(
        get_setting=AsyncMock(side_effect=lambda _k: settings_state["json"]),
        local_watchlists=AsyncMock(return_value=[]),
        local_watchlist_rows=AsyncMock(return_value=[]),
    )

    svc = DiscoveryEvidenceService(adapter, now_utc=lambda: now)
    req = EvidenceRequest(connection_id="conn-rev", snapshot_id=board.snapshot_id, conids=[101])

    b1 = await svc.evaluate(req, data=data, rs=rs, assessment=assessment, db=db)
    calls_after_first = history_mock.call_count
    assert b1.items[0].sector_etf is None  # Unknown sector stays None (Unclassified)
    assert b1.items[0].filter_state == "missing"  # Missing warm quote never passes verified

    # Same posture & rules -> hits evidence cache (zero new history calls)
    b2 = await svc.evaluate(req, data=data, rs=rs, assessment=assessment, db=db)
    assert history_mock.call_count == calls_after_first
    assert b2.rules_revision == b1.rules_revision

    # Posture change -> re-evaluates under new cache key
    posture_state["val"] = "healthy"
    b3 = await svc.evaluate(req, data=data, rs=rs, assessment=assessment, db=db)
    assert b3.posture == "healthy"
    assert history_mock.call_count == calls_after_first  # Only evaluation inputs changed.

    settings = PlaybookSettings()
    settings.lpb.rs = 91
    settings_state["json"] = settings.model_dump_json()
    b4 = await svc.evaluate(req, data=data, rs=rs, assessment=assessment, db=db)
    assert b4.rules_revision != b3.rules_revision
    assert history_mock.call_count == calls_after_first

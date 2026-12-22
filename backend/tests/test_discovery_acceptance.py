"""Slice 4 acceptance tests: 10-minute fake-clock load gate, market truth, and warm/cold latency."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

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
    history_mock.assert_awaited_once_with(101, "3y", "1d")
    assert adapter._discovery_budget.metrics["history_starts"] == 1
    assert b1.items[0].sector_etf is None  # Unknown sector stays None (Unclassified)
    assert b1.items[0].filter_state == "missing"  # Missing warm quote never passes verified

    # Same posture & rules -> hits evidence cache (zero new history calls)
    b2 = await svc.evaluate(req, data=data, rs=rs, assessment=assessment, db=db)
    assert history_mock.call_count == calls_after_first
    assert b2.rules_revision == b1.rules_revision

    now += timedelta(seconds=40)
    refreshed = await svc.evaluate(req, data=data, rs=rs, assessment=assessment, db=db)
    assert refreshed.items[0].valid_until == (now + timedelta(seconds=60)).isoformat()
    assert history_mock.call_count == calls_after_first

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


@pytest.mark.asyncio
async def test_ten_minute_registration_zero_overhead_and_warm_resolution_latency():
    import statistics
    import time
    from models.agent_comparison import ComparisonSelection
    from services.agent_comparison import resolve_comparison
    from services.comparison_registry import extract_scope_guard
    from services.plan_analysis import recent_completed_sessions

    async def _run_ten_minutes(with_identity: bool) -> dict[str, int]:
        clock = FakeClock()
        scan_calls = 0
        history_calls = 0
        writes = AsyncMock(side_effect=AssertionError("unexpected database write"))

        def req_sub(*_a, **_kw):
            nonlocal scan_calls
            scan_calls += 1
            return FakeScanList([_make_item(i, 6000 + i, f"T{i}") for i in range(5)])

        adapter, _ = _make_adapter([], connection_id="conn-bench", req_side_effect=req_sub)
        if with_identity:
            adapter.connected_account_id = lambda: "DU444444"
        scanner = TwsMarketScanner(adapter, mono=clock.mono, now_utc=clock.now_utc, sleep_fn=clock.sleep)
        budget = DiscoveryBudget(mono=clock.mono)
        adapter._market_scanner = scanner
        adapter._discovery_budget = budget
        q = SimpleNamespace(last=100.0, close=99.0, high=103.0, low=97.0, volume=500_000.0, ask=100.01, bid=100.0, entry_data_eligible=True, market_data_type="live")
        adapter._quote_pool = SimpleNamespace(
            get_warm=Mock(return_value=q),
            get_warm_with_meta=Mock(side_effect=lambda *a, **kw: (q, clock.now_utc(), False)),
            try_discovery_quote=Mock(return_value=q),
            release_discovery=lambda owner: None,
        )
        svc = DiscoveryEvidenceService(adapter, now_utc=clock.now_utc, mono=clock.mono)
        adapter._discovery_evidence = svc

        daily_bars = _make_daily_bars(40, base_close=100.0, volume=200_000.0)
        days = recent_completed_sessions(clock.now_utc(), 40)
        for bar, d in zip(daily_bars, days):
            bar["t"] = int(datetime.fromisoformat(d).replace(tzinfo=timezone.utc).timestamp() * 1000)

        async def _hist(*_a, **_kw):
            nonlocal history_calls
            history_calls += 1
            return {"data": daily_bars, "coverage": {"ath_status": "unknown"}}

        data = SimpleNamespace(
            history=_hist,
            contract_info=AsyncMock(side_effect=lambda cid: {"conid": cid, "symbol": f"T{cid - 6000}", "secType": "STK", "sector_etf": "XLK"}),
        )
        rs = SimpleNamespace(get_snapshot=lambda: SimpleNamespace(status="available", source_revision="rs-bench", items=[]))
        assess_resp = SimpleNamespace(posture="selective", evidence_session=days[-1])
        assessment = SimpleNamespace(get_assessment=AsyncMock(return_value=assess_resp), peek_current_assessment=lambda: assess_resp)
        db = SimpleNamespace(
            get_setting=AsyncMock(return_value=PlaybookSettings().model_dump_json()), set_setting=writes,
            local_watchlists=AsyncMock(return_value=[]),
            local_watchlist_rows=AsyncMock(return_value=[]),
        )

        for _ in range(30):  # 10 simulated minutes at 20s cadence
            t = svc.comparisons.begin(extract_scope_guard(adapter))
            board = await scanner.board(BoardRequest(preset_id="top_gainers"))
            svc.comparisons.record_board(t, board, ScannerHygieneFilters())
            batch = await svc.evaluate(
                EvidenceRequest(connection_id="conn-bench", snapshot_id=board.snapshot_id, conids=[6000, 6001, 6002]),
                data=data, rs=rs, assessment=assessment, db=db,
            )
            clock.advance(20.0)
            assert len(batch.items) == 3 and all(bool(row.evidence_ref) == with_identity for row in batch.items)
        pool = adapter._quote_pool
        return {"scans": scan_calls, "history": history_calls, "db_writes": writes.await_count,
                "quote_reads": pool.get_warm.call_count + pool.get_warm_with_meta.call_count,
                "subscriptions": pool.try_discovery_quote.call_count}

    baseline = await _run_ten_minutes(with_identity=False)
    registered = await _run_ten_minutes(with_identity=True)
    assert registered == baseline
    assert registered["scans"] == 30 and registered["db_writes"] == registered["subscriptions"] == 0

    # Warm local 2-row and 3-row resolution latency gate (p95 < 100 ms over >= 30 runs)
    clock = FakeClock()
    adapter, _ = _make_adapter([_make_item(i, 7000 + i, f"P{i}") for i in range(3)], connection_id="conn-lat")
    adapter.connected_account_id = lambda: "DU888888"
    scanner = TwsMarketScanner(adapter, mono=clock.mono, now_utc=clock.now_utc, sleep_fn=clock.sleep)
    adapter._market_scanner = scanner
    svc = DiscoveryEvidenceService(adapter, now_utc=clock.now_utc, mono=clock.mono)
    adapter._discovery_evidence = svc
    reg = svc.comparisons
    scope = extract_scope_guard(adapter)
    t_b = reg.begin(scope)
    b = await scanner.board(BoardRequest(preset_id="top_gainers"))
    reg.record_board(t_b, b, ScannerHygieneFilters())

    from models.agent_comparison import SourceMembership
    from models.discovery import Evidence, EvidenceBatch
    from services.comparison_registry import RowBatchProvenance, RowProvenance, normalize_filter_scope
    from services.discovery_evidence import _rules_revision
    from tests.test_agent_comparison import _bor_analysis

    now = clock.now_utc()
    t_r = reg.begin(scope)
    ev_items = [
        Evidence(conid=7000 + i, symbol=f"P{i}", sector_etf=("XLK", "XLI", "XLF")[i], rs_percentile=float(97 - i * 3),
                 analysis=_bor_analysis(conid=7000+i, rs=float(97 - i * 3)), daily_as_of="2026-12-11",
                 valid_until=(now + timedelta(seconds=60)).isoformat(), filter_state="verified")
        for i in range(3)
    ]
    batch = reg.record_rows(
        t_r,
        EvidenceBatch(
            connection_id="conn-lat", snapshot_id=b.snapshot_id, checked_at=now.isoformat(),
            session_date="2026-12-13", posture="selective", rules_revision=_rules_revision(PlaybookSettings()),
            leader_revision="rs-lat", items=ev_items, errors=[],
        ),
        RowBatchProvenance(
            assessment_session="2026-12-11",
            rows_by_conid={7000 + i: RowProvenance(sources=SourceMembership(broker=True, leaders=True), filter_scope=normalize_filter_scope(ScannerHygieneFilters())) for i in range(3)},
        ),
    )
    t_s = reg.begin(scope)
    srows = reg.record_sectors(t_s, [
        {"symbol": "XLK", "rs_1w": 1.4, "session_date": "2026-12-11", "coverage": "available"},
        {"symbol": "XLI", "rs_1w": 3.2, "session_date": "2026-12-11", "coverage": "available"},
        {"symbol": "XLF", "rs_1w": 0.0, "session_date": "2026-12-11", "coverage": "available"},
    ])
    rs = SimpleNamespace(get_snapshot=lambda: SimpleNamespace(
        status="available", source_revision="rs-lat",
        items=[SimpleNamespace(conid=7000 + i, symbol=f"P{i}", published_percentile=float(97 - i * 3)) for i in range(3)],
    ))
    assess = SimpleNamespace(peek_current_assessment=lambda: SimpleNamespace(posture="selective", evidence_session="2026-12-11"))
    db = SimpleNamespace(get_setting=AsyncMock(return_value=PlaybookSettings().model_dump_json()), local_watchlists=AsyncMock(return_value=[]), local_watchlist_rows=AsyncMock(return_value=[]))

    sel2 = ComparisonSelection(connection_id="conn-lat", selected_ref=batch.items[0].evidence_ref, peer_refs=[batch.items[1].evidence_ref], sector_ref=srows[0]["sector_ref"], snapshot_id=b.snapshot_id, source="broker", playbook_id="bor")
    sel3 = ComparisonSelection(connection_id="conn-lat", selected_ref=batch.items[0].evidence_ref, peer_refs=[batch.items[1].evidence_ref, batch.items[2].evidence_ref], sector_ref=srows[0]["sector_ref"], snapshot_id=b.snapshot_id, source="broker", playbook_id="bor")

    for sel in (sel2, sel3):
        lat_ms = []
        for _ in range(35):
            t0 = time.perf_counter()
            res = await resolve_comparison(sel, adapter=adapter, db=db, rs=rs, assessment=assess)
            lat_ms.append((time.perf_counter() - t0) * 1000.0)
            assert res.status == "ready"
        lat_ms.sort()
        p95 = lat_ms[int(len(lat_ms) * 0.95)]
        assert p95 < 100.0
        assert statistics.median(lat_ms) < 50.0

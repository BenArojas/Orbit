"""Tests for discovery domain math, evidence evaluation, and warm-only prices."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from domain.discovery import (
    aligned_sector_strength,
    average_dollar_volume,
    filter_eligibility,
    session_range_pct,
)
from models.discovery import EvidenceRequest, FilterMetrics
from models.market_scanner import BoardRequest, ScannerHygieneFilters
from models.plan_engine import PlaybookSettings
from services.discovery_budget import DiscoveryBudget
from services.discovery_evidence import DiscoveryEvidenceService
from services.tws_market_scanner import TwsMarketScanner
from services.plan_analysis import recent_completed_sessions
from services.sectors import SectorService
from tests.test_market_scanner import FakeScanList, _make_adapter, _make_item


def _make_daily_bars(n: int = 25, *, base_close: float = 100.0, volume: float = 100_000.0, start_day: int = 1):
    # Generate completed XNYS weekday sessions in Oct/Nov 2026
    bars = []
    d = datetime(2026, 9, 1, 16, 0, tzinfo=timezone.utc)
    while len(bars) < n:
        if d.weekday() < 5:
            c = round(base_close + len(bars) * 0.5, 2)
            bars.append({
                "t": int(d.timestamp() * 1000),
                "date": d.date().isoformat(),
                "o": c - 0.5,
                "h": c + 1.0,
                "l": c - 1.0,
                "c": c,
                "v": volume,
            })
        d += timedelta(days=1)
    return bars


def test_average_dollar_volume_requires_20_complete_sessions():
    bars = _make_daily_bars(19, base_close=100.0, volume=100_000.0)
    assert average_dollar_volume(bars, window=20) is None

    bars20 = _make_daily_bars(20, base_close=100.0, volume=100_000.0)
    adv = average_dollar_volume(bars20, window=20)
    assert adv is not None and isinstance(adv, Decimal)
    assert adv > Decimal("10000000")

    # Zero volume is a valid measured value
    zero_bars = _make_daily_bars(20, base_close=50.0, volume=0.0)
    assert average_dollar_volume(zero_bars, window=20) == Decimal("0.00")

    # Corrupted bar inside the 20-session window invalidates sample
    bad_bars = list(bars20)
    bad_bars[-3] = {**bad_bars[-3], "v": None}
    assert average_dollar_volume(bad_bars, window=20) is None


def test_aligned_sector_strength_uses_identical_session_dates_and_valid_zero():
    spy = [
        {"date": "2026-11-02", "c": 100.0},
        {"date": "2026-11-03", "c": 101.0},
        {"date": "2026-11-04", "c": 102.0},
        {"date": "2026-11-05", "c": 103.0},
        {"date": "2026-11-06", "c": 104.0},
        {"date": "2026-11-09", "c": 105.0},
    ]
    etf_lead = [
        {"date": "2026-11-02", "c": 200.0},
        {"date": "2026-11-03", "c": 202.0},
        {"date": "2026-11-04", "c": 204.0},
        {"date": "2026-11-05", "c": 206.0},
        {"date": "2026-11-06", "c": 210.0},
        {"date": "2026-11-09", "c": 216.0},  # +8% vs SPY +5% => +3.0 pp
    ]
    assert aligned_sector_strength(etf_lead, spy, 5) == 3.0

    # Valid 0.0 pp excess return
    etf_flat = [{"date": b["date"], "c": b["c"] * 2.0} for b in spy]
    assert aligned_sector_strength(etf_flat, spy, 5) == 0.0

    # Missing one session breaks 5-session window
    etf_short = etf_lead[1:]
    assert aligned_sector_strength(etf_short, spy, 5) is None
    longer_spy = [{"date": "2026-10-30", "c": 100}, *spy]
    for missing in (2, 5):
        incomplete = [longer_spy[0], *etf_lead[:missing], *etf_lead[missing + 1:]]
        assert aligned_sector_strength(incomplete, longer_spy, 5) is None


def test_filter_eligibility_rejects_unknowns_from_verified():
    filters = ScannerHygieneFilters(min_price=5.0, min_avg_dollar_volume=5_000_000.0, min_daily_swing_pct=1.5)
    # All missing -> missing, never verified
    d_missing = filter_eligibility(FilterMetrics(), filters)
    assert d_missing.state == "missing"
    assert set(d_missing.reasons) == {"missing_price", "missing_adv_20d", "missing_range_pct"}

    # Known failure overrides missing
    d_fail = filter_eligibility(FilterMetrics(last_price=2.0), filters)
    assert d_fail.state == "filtered"
    assert d_fail.reasons == ["price_below_min"]

    # Complete passing metrics -> verified
    d_ok = filter_eligibility(
        FilterMetrics(last_price=50.0, avg_dollar_volume_20d=Decimal("12000000.00"), range_pct=2.4),
        filters,
    )
    assert d_ok.state == "verified"
    assert d_ok.reasons == []
    assert session_range_pct(102.0, 100.0, 100.0) == 2.0
    assert session_range_pct(99.0, 100.0, 100.0) is None


@pytest.mark.asyncio
async def test_evidence_verifies_connection_snapshot_membership_and_warm_prices():
    now = datetime(2026, 12, 13, 16, 0, tzinfo=timezone.utc)
    items = [_make_item(0, 101, "NVDA", "NVIDIA")]
    adapter, _ = _make_adapter(items, connection_id="conn-live")
    adapter._market_scanner = TwsMarketScanner(adapter)
    adapter._discovery_budget = DiscoveryBudget()

    # Warm quote helper with meta
    warm_snap = SimpleNamespace(
        last=142.36, close=141.80, high=143.50, low=140.50, volume=1_200_000.0,
        ask=142.38, bid=142.34, entry_data_eligible=True, market_data_type="live",
    )
    stale_snap = SimpleNamespace(
        last=99.0, close=98.0, high=100.0, low=97.0, volume=500.0,
        ask=None, bid=None, entry_data_eligible=False, market_data_type="delayed",
    )
    adapter._quote_pool = SimpleNamespace(
        get_warm=lambda cid, max_age_sec=5.0: warm_snap if cid == 101 else None,
        get_warm_with_meta=lambda cid, max_age_sec=5.0: (
            (warm_snap, now, False) if cid == 101 else ((stale_snap, now - timedelta(seconds=30), True) if cid == 202 else (None, None, False))
        ),
        try_discovery_quote=lambda cid, meta, owner: warm_snap if cid == 101 else None,
        release_discovery=lambda owner: None,
    )

    board = await adapter._market_scanner.board(BoardRequest(preset_id="top_gainers"))
    assert board.snapshot_id is not None

    daily_bars = _make_daily_bars(60, base_close=100.0, volume=200_000.0)
    for bar, date in zip(daily_bars, recent_completed_sessions(now, 60)):
        bar["t"] = int(datetime.fromisoformat(date).replace(tzinfo=timezone.utc).timestamp() * 1000)
    data = SimpleNamespace(
        history=AsyncMock(return_value={"data": daily_bars, "coverage": {"ath_status": "unknown"}}),
        contract_info=AsyncMock(return_value={"symbol": "NVDA", "secType": "STK", "sector_etf": "XLK", "sector_etf_source": "ibkr"}),
    )
    rs = SimpleNamespace(get_snapshot=lambda: SimpleNamespace(status="available", as_of="2026-12-12", items=[]))
    assessment = SimpleNamespace(get_assessment=AsyncMock(return_value=SimpleNamespace(posture="selective")))
    db = SimpleNamespace(
        get_setting=AsyncMock(return_value=PlaybookSettings().model_dump_json()),
        local_watchlists=AsyncMock(return_value=[]),
        local_watchlist_rows=AsyncMock(return_value=[]),
    )

    svc = DiscoveryEvidenceService(adapter, now_utc=lambda: now)

    # Connection mismatch -> 409
    with pytest.raises(HTTPException) as exc_conn:
        await svc.evaluate(
            EvidenceRequest(connection_id="wrong-conn", snapshot_id=board.snapshot_id, conids=[101]),
            data=data, rs=rs, assessment=assessment, db=db,
        )
    assert exc_conn.value.status_code == 409

    # Expired/unknown snapshot -> 409
    with pytest.raises(HTTPException) as exc_snap:
        await svc.evaluate(
            EvidenceRequest(connection_id="conn-live", snapshot_id="expired-id", conids=[101]),
            data=data, rs=rs, assessment=assessment, db=db,
        )
    assert exc_snap.value.status_code == 409

    # Valid member + non-member in same batch
    batch = await svc.evaluate(
        EvidenceRequest(connection_id="conn-live", snapshot_id=board.snapshot_id, conids=[101, 999]),
        data=data, rs=rs, assessment=assessment, db=db,
    )
    assert len(batch.items) == 1
    assert batch.items[0].symbol == "NVDA"
    assert batch.items[0].sector_etf == "XLK"
    assert batch.items[0].filter_state == "verified"
    assert len(batch.items[0].chart) == 40
    assert batch.items[0].avg_dollar_volume_20d is not None
    assert len(batch.errors) == 1 and batch.errors[0].conid == 999 and batch.errors[0].code == "not_in_universe"

    # Warm-only prices: live returns last, stale hides last, absent is missing
    prices = svc.prices([101, 202, 303], "conn-live")
    by_id = {p.conid: p for p in prices.items}
    assert by_id[101].state == "live" and by_id[101].last == 142.36
    assert by_id[202].state == "stale" and by_id[202].last is None
    assert by_id[303].state == "missing" and by_id[303].last is None

    requests = []
    adapter._quote_pool.prioritize_visible_quotes = lambda contracts, owner: requests.append(list(contracts))
    svc.visible_prices([101, 999], "wrong-conn")
    svc.prices([101, 999], "conn-live")
    assert requests == []
    svc.visible_prices([101, 999], "conn-live")
    assert requests == [[101]]

    # Visible quote priority is capped at 5 rows so slot 6 stays free for offscreen sampling
    for cid in range(102, 108):
        svc._verified_stocks[("conn-live", cid)] = (svc._mono() + 120, {"conid": cid, "secType": "STK"})
    requests.clear()
    svc.visible_prices([101, 102, 103, 104, 105, 106, 107], "conn-live")
    assert requests == [[101, 102, 103, 104, 105]]

    warm_snap.market_data_type = "frozen"
    expired = await svc.evaluate(
        EvidenceRequest(connection_id="conn-live", snapshot_id=board.snapshot_id, conids=[101]),
        data=data, rs=rs, assessment=assessment, db=db,
    )
    assert expired.items[0].filter_state == "missing"
    observation = svc.prices([101], "conn-live").items[0]
    assert observation.state == "stale" and observation.last is None


@pytest.mark.asyncio
async def test_below_broker_floor_skips_intraday_history_and_offscreen_quote_sampling():
    now = datetime(2026, 12, 14, 15, 0, tzinfo=timezone.utc)  # 10:00 ET during ORB window
    items = [_make_item(0, 101, "THIN", "Thin Co"), _make_item(1, 102, "LIQ", "Liquid Co")]
    adapter, _ = _make_adapter(items, connection_id="conn-live")
    adapter._market_scanner = TwsMarketScanner(adapter)
    adapter._discovery_budget = DiscoveryBudget()

    warm_snap = SimpleNamespace(
        last=50.0, close=49.0, high=51.0, low=48.5, volume=500_000.0,
        ask=50.05, bid=49.95, entry_data_eligible=True, market_data_type="live",
    )
    sampled: list[int] = []

    async def _sample(cid, meta, max_age_sec=5.0):
        sampled.append(cid)
        return (warm_snap, now, False)

    adapter._quote_pool = SimpleNamespace(
        get_warm=lambda cid, max_age_sec=5.0: None,
        get_warm_with_meta=lambda cid, max_age_sec=5.0: (None, None, False),
        get_discovery_trade=lambda cid, max_age_sec=5.0: (None, None, False),
        sample_discovery_trade=_sample,
        release_discovery=lambda owner: None,
    )
    board = await adapter._market_scanner.board(BoardRequest(preset_id="top_gainers"))

    def _bars(vol: float):
        bars = _make_daily_bars(60, base_close=10.0, volume=vol)
        for bar, date in zip(bars, recent_completed_sessions(now, 60)):
            bar["t"] = int(datetime.fromisoformat(date).replace(tzinfo=timezone.utc).timestamp() * 1000)
        return bars

    history_calls: list[tuple[int, str]] = []

    async def _history(conid, period, bar, **_kw):
        history_calls.append((conid, bar))
        if bar == "5min":
            return {"data": [{"t": int(now.timestamp() * 1000) - 300_000, "o": 50.0, "h": 51.0, "l": 49.0, "c": 50.5, "v": 100_000}]}
        return {"data": _bars(10_000.0 if conid == 101 else 5_000_000.0), "coverage": {"ath_status": "unknown"}}

    data = SimpleNamespace(
        history=_history,
        contract_info=AsyncMock(side_effect=lambda cid: {
            "conid": cid, "symbol": "THIN" if cid == 101 else "LIQ", "secType": "STK", "sector_etf": "XLK", "sector_etf_source": "ibkr",
        }),
    )
    rs = SimpleNamespace(get_snapshot=lambda: SimpleNamespace(status="available", as_of="2026-12-12", items=[]))
    assessment = SimpleNamespace(get_assessment=AsyncMock(return_value=SimpleNamespace(posture="healthy")))
    db = SimpleNamespace(
        get_setting=AsyncMock(return_value=PlaybookSettings().model_dump_json()),
        local_watchlists=AsyncMock(return_value=[]),
        local_watchlist_rows=AsyncMock(return_value=[]),
    )

    svc = DiscoveryEvidenceService(adapter, now_utc=lambda: now)
    batch = await svc.evaluate(
        EvidenceRequest(connection_id="conn-live", snapshot_id=board.snapshot_id, conids=[101, 102]),
        data=data, rs=rs, assessment=assessment, db=db,
    )
    by_id = {item.conid: item for item in batch.items}
    assert by_id[101].filter_state == "filtered" and "adv_below_min" in by_id[101].filter_reasons
    assert by_id[102].filter_state == "verified"
    assert (101, "5min") not in history_calls and (102, "5min") in history_calls
    assert sampled == [102]


@pytest.mark.asyncio
async def test_discovery_trade_accepts_45s_active_print_while_orb_spread_keeps_5s_gate():
    now = datetime(2026, 12, 14, 15, 0, tzinfo=timezone.utc)
    trade_20s_ago = now - timedelta(seconds=20)
    book_20s_ago = now - timedelta(seconds=20)
    snap = SimpleNamespace(
        last=52.5, close=50.0, high=53.0, low=49.5, volume=400_000.0,
        ask=52.55, bid=52.45, received_at=book_20s_ago,
        entry_data_eligible=True, market_data_type="live",
    )
    adapter = SimpleNamespace(
        _connection_id="conn-live",
        is_connected=lambda: True,
        _quote_pool=SimpleNamespace(
            get_warm_with_meta=lambda cid, max_age_sec=5.0: (None, None, False),
            get_discovery_trade=lambda cid, max_age_sec=45.0: (snap, trade_20s_ago, False),
        ),
    )
    svc = DiscoveryEvidenceService(adapter, now_utc=lambda: now)
    obs = svc.prices([101], "conn-live").items[0]
    assert obs.state == "live" and obs.last == 52.5
    assert obs.valid_until == (trade_20s_ago + timedelta(seconds=45)).isoformat()
    # ORB spread deadlines remain strictly gated at 5s
    assert svc._orb_spread_deadlines(snap, trade_20s_ago, now) == (None, None)
    fresh_snap = SimpleNamespace(**{**vars(snap), "received_at": now - timedelta(seconds=2)})
    orb_utc, orb_mono = svc._orb_spread_deadlines(fresh_snap, now - timedelta(seconds=2), now)
    assert orb_utc == now + timedelta(seconds=3) and orb_mono is not None


@pytest.mark.asyncio
async def test_evidence_classifies_etfs_without_missing_sector_and_uses_rs_catalog_fallback():
    now = datetime(2026, 12, 14, 15, 0, tzinfo=timezone.utc)
    days = recent_completed_sessions(now, 25)
    daily = [
        {"t": int(datetime.fromisoformat(d).replace(tzinfo=timezone.utc).timestamp() * 1000),
         "o": 49.0, "h": 51.0, "l": 48.0, "c": 50.0, "v": 2_000_000.0}
        for d in days
    ]
    snap = SimpleNamespace(
        last=50.5, close=50.0, high=51.0, low=49.0, volume=500_000.0,
        ask=50.55, bid=50.45, entry_data_eligible=True, market_data_type="live",
    )
    pool = SimpleNamespace(
        sample_discovery_trade=AsyncMock(return_value=(snap, now - timedelta(seconds=2), False)),
    )
    adapter = SimpleNamespace(
        _connection_id="conn-meta",
        is_connected=lambda: True,
        _quote_pool=pool,
        _market_scanner=SimpleNamespace(get_snapshot=lambda cid, sid: None),
    )
    meta_by_conid = {
        301: {"conid": 301, "symbol": "SOXS", "secType": "STK", "sector_etf": None, "sector_etf_source": "etf", "sector_mapping_status": "etf"},
        302: {"conid": 302, "symbol": "ACME", "secType": "STK", "sector_etf": None, "sector_etf_source": None, "sector_mapping_status": "unknown"},
    }
    data = SimpleNamespace(
        history=AsyncMock(return_value={"data": daily, "coverage": {"ath_status": "unknown"}}),
        contract_info=AsyncMock(side_effect=lambda cid: meta_by_conid[cid]),
    )
    rs = SimpleNamespace(
        get_snapshot=lambda: SimpleNamespace(status="stale", items=[]),
        sector_for_symbol=lambda sym: "Healthcare" if sym == "ACME" else None,
    )
    db = SimpleNamespace(
        get_setting=AsyncMock(return_value=PlaybookSettings().model_dump_json()),
        local_watchlists=AsyncMock(return_value=[{"id": "wl-1"}]),
        local_watchlist_rows=AsyncMock(return_value=[{"conid": 301, "symbol": "SOXS"}, {"conid": 302, "symbol": "ACME"}]),
    )
    assessment = SimpleNamespace(get_assessment=AsyncMock(return_value=SimpleNamespace(posture="healthy")))
    svc = DiscoveryEvidenceService(adapter, now_utc=lambda: now)
    batch = await svc.evaluate(
        EvidenceRequest(connection_id="conn-meta", snapshot_id=None, conids=[301, 302]),
        data=data, rs=rs, assessment=assessment, db=db,
    )
    by_sym = {item.symbol: item for item in batch.items}
    assert by_sym["SOXS"].sector_etf is None
    assert by_sym["SOXS"].sector_mapping_status == "etf"
    assert "sector_mapping" not in by_sym["SOXS"].missing
    assert by_sym["ACME"].sector_etf == "XLV"
    assert by_sym["ACME"].sector_source == "rs_catalog"
    assert by_sym["ACME"].sector_mapping_status == "mapped"
    assert "sector_mapping" not in by_sym["ACME"].missing


@pytest.mark.asyncio
async def test_strip_reuses_completed_sessions_and_never_substitutes_yesterday_for_live_prices(monkeypatch):
    from constants import SECTOR_BENCHMARK, SECTOR_ETFS
    from services import sectors

    monkeypatch.setattr(sectors, "SECTORS_CACHE_TTL_SEC", 60)
    now = datetime.now(timezone.utc)
    days = recent_completed_sessions(now, 64)
    bars = _make_daily_bars(64)
    for bar, date in zip(bars, days):
        bar["t"] = int(datetime.fromisoformat(date).replace(tzinfo=timezone.utc).timestamp() * 1000)
    pool = SimpleNamespace(get_warm=lambda *args, **kwargs: None)
    adapter = SimpleNamespace(_connection_id="strip-test", _discovery_budget=DiscoveryBudget(), _quote_pool=pool)
    data = SimpleNamespace(adapter=adapter, history=AsyncMock(return_value={"data": bars}))
    service = SectorService(data)
    symbols = [SECTOR_BENCHMARK, *(row["symbol"] for row in SECTOR_ETFS)]
    service._conid_cache = dict(zip(symbols, range(1, len(symbols) + 1)))

    first = await service.get_sector_rotation_strip(force_refresh=True)
    assert len(first) == 11 and all(row["rs_1w"] == 0 for row in first)
    assert all(row["rs_intraday"] is None and row["ret_intraday"] is None for row in first)
    pool.get_warm = lambda cid, **kwargs: SimpleNamespace(market_data_type="live", last=100 + cid, close=100)
    again = await service.get_sector_rotation_strip()
    assert data.history.await_count == 12
    assert all(row["rs_intraday"] == row["conid"] - 1 for row in again)

    bars.pop(-3)
    missing = await service.get_sector_rotation_strip(force_refresh=True)
    assert all(row["rs_1w"] is None and row["coverage"] == "missing" for row in missing)


@pytest.mark.asyncio
async def test_rotation_strip_router_preserves_499_cancellation_and_resets_scope():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from deps import get_sectors, get_tws_adapter
    from request_cancellation import ClientDisconnected
    from routers import sectors as sectors_router

    adapter, _ = _make_adapter([], connection_id="conn-cancel")
    adapter.connected_account_id = lambda: "DU111222"
    adapter._discovery_evidence = DiscoveryEvidenceService(adapter)

    async def _raise_disconnect():
        raise ClientDisconnected("client gone")

    service = SimpleNamespace(get_sector_rotation_strip=_raise_disconnect)
    app = FastAPI()
    app.include_router(sectors_router.router)
    app.dependency_overrides[get_tws_adapter] = lambda: adapter
    app.dependency_overrides[get_sectors] = lambda: service

    client = TestClient(app)
    resp = client.get("/sectors/rotation-strip")
    assert resp.status_code == 499
    assert not adapter._discovery_evidence.comparisons._sectors


@pytest.mark.asyncio
async def test_sector_strip_reuses_assessment_history_before_spending_budget():
    from services.tws_history_cache import TwsHistoryCache, completed_session_key

    now = datetime.now(timezone.utc)
    days = recent_completed_sessions(now, 64)
    bars = _make_daily_bars(64)
    for bar, day in zip(bars, days):
        bar["t"] = int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp() * 1000)
    cache = TwsHistoryCache()
    cache.set_bars(1, "1 Y", "1 day", completed_session_key(now), {"data": bars})
    budget = SimpleNamespace(run=AsyncMock(return_value={"data": bars}))
    adapter = SimpleNamespace(_history_cache=cache, _discovery_budget=budget)
    data = SimpleNamespace(adapter=adapter, history=AsyncMock(), history_bars=AsyncMock())
    service = SectorService(data)
    result = await service._sector_bars(1, "warm-year", days, now, False)
    assert [bar["date"] for bar in result] == days
    budget.run.assert_not_awaited()
    await service._sector_bars(2, "cold", days, now, False)
    budget.run.assert_awaited_once()
    await budget.run.await_args.args[1]()
    data.history_bars.assert_awaited_once_with(2, period="4m", bar="1d")
    data.history.assert_not_awaited()

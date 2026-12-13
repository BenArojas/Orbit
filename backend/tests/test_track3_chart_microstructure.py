"""Track 3 tests: chart session overlays (PDH/PDL/PDC/PMH/PML/VWAP/ATR) and RVOL/spread."""
from datetime import datetime, timezone

from services.chart_overlays import (
    build_chart_overlays,
    compute_atr_14,
    compute_prior_day_levels,
    compute_session_vwap,
)
from services.microstructure import compute_spread_metrics, compute_tod_rvol


def test_chart_overlays_atr_prior_day_and_vwap():
    day1_ms = int(datetime(2026, 6, 12, 20, 0, tzinfo=timezone.utc).timestamp() * 1000)
    day2_ms = int(datetime(2026, 6, 15, 20, 0, tzinfo=timezone.utc).timestamp() * 1000)
    daily = [
        {"t": day1_ms, "o": 99.0, "h": 102.0, "l": 98.0, "c": 101.0, "v": 1000},
        {"t": day2_ms, "o": 101.0, "h": 105.0, "l": 100.0, "c": 104.0, "v": 1200},
    ]
    assert compute_atr_14(daily) == 5.0
    prior = compute_prior_day_levels(daily, datetime(2026, 6, 15, 16, 0, tzinfo=timezone.utc))
    assert prior == {"pdh": 102.0, "pdl": 98.0, "pdc": 101.0}

    bar1 = int(datetime(2026, 6, 15, 13, 35, tzinfo=timezone.utc).timestamp() * 1000)
    bar2 = int(datetime(2026, 6, 15, 13, 40, tzinfo=timezone.utc).timestamp() * 1000)
    intraday = [
        {"t": bar1, "o": 100.0, "h": 103.0, "l": 97.0, "c": 100.0, "v": 100},
        {"t": bar2, "o": 100.0, "h": 106.0, "l": 100.0, "c": 103.0, "v": 100},
    ]
    vwap = compute_session_vwap(intraday)
    assert len(vwap) == 2
    assert vwap[0]["value"] == 100.0
    assert vwap[1]["value"] == 101.5

    built = build_chart_overlays(
        daily_bars=daily,
        intraday_bars=intraday,
        now=datetime(2026, 6, 15, 16, 0, tzinfo=timezone.utc),
        extended_hours_included=True,
    )
    assert built["extended_hours_included"] is True
    assert built["atr_14"] == 5.0


def test_microstructure_rvol_and_spread():
    d1 = int(datetime(2026, 6, 12, 13, 30, tzinfo=timezone.utc).timestamp() * 1000)
    d2 = int(datetime(2026, 6, 15, 13, 30, tzinfo=timezone.utc).timestamp() * 1000)
    rvol = compute_tod_rvol(
        [{"t": d1, "v": 1000}, {"t": d2, "v": 2500}],
        datetime(2026, 6, 15, 13, 50, tzinfo=timezone.utc),
    )
    assert rvol["rvol"] == 2.5
    assert rvol["today_volume"] == 2500

    tight = compute_spread_metrics(100.00, 100.02)
    assert tight["verdict"] == "tight"
    assert tight["spread_cents"] == 2.0

    wide = compute_spread_metrics(100.00, 100.50)
    assert wide["verdict"] == "wide"

    missing = compute_spread_metrics(None, 100.00)
    assert missing["verdict"] == "unavailable"


def test_microstructure_rvol_metadata_and_coalesced_history():
    import asyncio
    from types import SimpleNamespace
    from services.microstructure import build_microstructure_snapshot, clear_microstructure_cache

    clear_microstructure_cache()
    now = datetime(2026, 6, 15, 14, 20, tzinfo=timezone.utc)
    d1 = int(datetime(2026, 6, 11, 14, 15, tzinfo=timezone.utc).timestamp() * 1000)
    d2 = int(datetime(2026, 6, 12, 14, 15, tzinfo=timezone.utc).timestamp() * 1000)
    d3 = int(datetime(2026, 6, 15, 14, 15, tzinfo=timezone.utc).timestamp() * 1000)
    bars = [{"t": day - offset * 900_000, "v": vol}
            for day, vol in [(d1, 1000), (d2, 2000), (d3, 3000)] for offset in (3, 2, 1)]

    # Validate dated cutoff, session count, and missing-today handling.
    res = compute_tod_rvol(bars, now)
    assert res["rvol"] == 2.0
    assert res["rvol_sessions"] == 2
    assert res["rvol_as_of"] is not None and res["rvol_as_of"].startswith("2026-06-15T10:15:00")
    no_today = compute_tod_rvol(bars[:-1], now)
    assert no_today["rvol"] is None and no_today["rvol_sessions"] == 0 and no_today["rvol_as_of"] is None

    # Coalesce concurrent/repeated reads per (connection_id, conid, 15-min bucket) and reuse warm quote.
    calls = {"history": 0, "get_quote": 0}

    class _Data:
        async def history_bars(self, conid, period, bar):
            calls["history"] += 1
            await asyncio.sleep(0.01)
            return {"data": bars}

    class _Pool:
        def is_active(self):
            return True

        def get_warm(self, conid):
            return SimpleNamespace(bid=99.96, ask=99.98, market_data_type="live", freshness="fresh")

    class _Adapter:
        _connection_id = "conn-1"
        _quote_pool = _Pool()

        def is_connected(self):
            return True

        async def get_quote(self, conid):
            calls["get_quote"] += 1
            return SimpleNamespace(bid=1.0, ask=2.0)

    async def _exercise():
        adapter, data = _Adapter(), _Data()
        s1, s2 = await asyncio.gather(
            build_microstructure_snapshot(adapter, data, 101, now),
            build_microstructure_snapshot(adapter, data, 101, datetime(2026, 6, 15, 14, 25, tzinfo=timezone.utc)),
        )
        assert calls["history"] == 1
        assert calls["get_quote"] == 0
        assert s1["rvol"] == 2.0 and s1["rvol_sessions"] == 2 and s1["spread_cents"] == 2.0
        assert s2["rvol"] == s1["rvol"]

        # Next 15-minute bucket triggers a fresh read.
        await build_microstructure_snapshot(adapter, data, 101, datetime(2026, 6, 15, 14, 31, tzinfo=timezone.utc))
        assert calls["history"] == 2

        # New connection_id invalidates reuse.
        adapter._connection_id = "conn-2"
        await build_microstructure_snapshot(adapter, data, 101, datetime(2026, 6, 15, 14, 32, tzinfo=timezone.utc))
        assert calls["history"] == 3

    asyncio.run(_exercise())
    clear_microstructure_cache()


def test_rvol_uses_matching_completed_windows_and_never_counts_duplicates():
    now = datetime(2026, 6, 15, 14, 5, tzinfo=timezone.utc)
    def bar(day, minute, v):
        stamp = datetime(2026, 6, day, 13 + minute // 60, minute % 60, tzinfo=timezone.utc)
        return {"t": int(stamp.timestamp() * 1000), "v": v}
    rows = [bar(11, 30, 12000), bar(12, 30, 100), bar(12, 45, 300), bar(12, 60, 900),
            bar(15, 30, 400), bar(15, 45, 400), bar(15, 45, 400), bar(15, 60, 9000)]
    result = compute_tod_rvol(rows, now)
    assert result["today_volume"] == 800
    assert result["rvol"] == 2 and result["rvol_sessions"] == 1
    assert result["rvol_as_of"].startswith("2026-06-15T10:00:00")
    assert compute_tod_rvol(rows[:4] + rows[5:], now)["rvol"] is None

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
    d1 = int(datetime(2026, 6, 12, 14, 0, tzinfo=timezone.utc).timestamp() * 1000)
    d2 = int(datetime(2026, 6, 15, 14, 0, tzinfo=timezone.utc).timestamp() * 1000)
    rvol = compute_tod_rvol(
        [{"t": d1, "v": 1000}, {"t": d2, "v": 2500}],
        datetime(2026, 6, 15, 14, 5, tzinfo=timezone.utc),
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

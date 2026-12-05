"""Unit tests for pure XNYS-aligned Polars bar resampling and split detection."""
from datetime import date, datetime, timedelta, timezone

from domain.bar_resampler import has_split_adjustment, resample_daily_bars


def _daily_bar(d: date, o: float, h: float, l: float, c: float, v: float = 1000.0) -> dict:
    ts = int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp() * 1000)
    return {"t": ts, "o": o, "h": h, "l": l, "c": c, "v": v}


def test_resample_daily_to_weekly_excludes_incomplete_current_week():
    # Week 1: Mon Nov 16 - Fri Nov 20, 2026 (complete)
    # Week 2: Mon Nov 23 - Tue Nov 24, 2026 (incomplete as of Tue noon ET)
    bars = [
        _daily_bar(date(2026, 11, 16), 100, 105, 99, 104, 100),
        _daily_bar(date(2026, 11, 17), 104, 108, 103, 106, 200),
        _daily_bar(date(2026, 11, 20), 106, 110, 102, 109, 300),
        _daily_bar(date(2026, 11, 23), 109, 112, 108, 111, 150),
        _daily_bar(date(2026, 11, 24), 111, 113, 110, 112, 150),
    ]
    now = datetime(2026, 11, 24, 17, 0, tzinfo=timezone.utc)
    weekly = resample_daily_bars(bars, "1 week", now=now)
    assert len(weekly) == 1
    assert weekly[0]["o"] == 100.0
    assert weekly[0]["h"] == 110.0
    assert weekly[0]["l"] == 99.0
    assert weekly[0]["c"] == 109.0
    assert weekly[0]["v"] == 600.0


def test_resample_daily_to_monthly_aggregates_completed_months():
    bars = [
        _daily_bar(date(2026, 10, 1), 50, 55, 49, 52, 100),
        _daily_bar(date(2026, 10, 30), 52, 60, 51, 58, 250),
        _daily_bar(date(2026, 11, 2), 58, 62, 57, 61, 100),
    ]
    now = datetime(2026, 11, 10, 17, 0, tzinfo=timezone.utc)
    monthly = resample_daily_bars(bars, "1 month", now=now)
    assert len(monthly) == 1
    assert monthly[0]["o"] == 50.0
    assert monthly[0]["h"] == 60.0
    assert monthly[0]["l"] == 49.0
    assert monthly[0]["c"] == 58.0
    assert monthly[0]["v"] == 350.0


def test_split_adjustment_detection():
    d1, d2 = date(2026, 11, 19), date(2026, 11, 20)
    cached = [_daily_bar(d1, 200, 205, 198, 200), _daily_bar(d2, 200, 206, 199, 204)]
    same = [_daily_bar(d2, 200, 206, 199, 204.01), _daily_bar(d2 + timedelta(days=3), 205, 210, 204, 209)]
    split = [_daily_bar(d2, 100, 103, 99.5, 102.0), _daily_bar(d2 + timedelta(days=3), 102.5, 105, 102, 104.5)]
    assert has_split_adjustment(cached, same) is False
    assert has_split_adjustment(cached, split) is True

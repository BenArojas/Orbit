import datetime as dt
from zoneinfo import ZoneInfo

import exchange_calendars as xcals

from services.market_extended_quotes import classify_extended_bar

ET = ZoneInfo("America/New_York")


def _bar(when: dt.datetime, close: float) -> dict:
    return {"t": int(when.timestamp() * 1000), "o": close, "h": close, "l": close, "c": close, "v": 100}


def test_classify_extended_bar_returns_pre_market_before_rth_open():
    cal = xcals.get_calendar("XNYS")
    # Monday Nov 30, 2026 at 08:45 ET (expected completed session is Friday Nov 27, 2026)
    now = dt.datetime(2026, 11, 30, 8, 45, tzinfo=ET)
    expected = dt.date(2026, 11, 27)
    bars = [
        _bar(dt.datetime(2026, 11, 27, 15, 55, tzinfo=ET), 600.00),
        _bar(dt.datetime(2026, 11, 27, 17, 10, tzinfo=ET), 601.00),
        _bar(dt.datetime(2026, 11, 30, 8, 40, tzinfo=ET), 603.00),
    ]
    quote = classify_extended_bar(bars, expected, 600.00, now, cal)
    assert quote is not None
    assert quote.session == "pre_market"
    assert quote.price == 603.00
    assert quote.change == 3.00
    assert abs((quote.change_percent or 0) - 0.005) < 1e-9


def test_classify_extended_bar_returns_after_hours_after_rth_close_and_none_during_rth():
    cal = xcals.get_calendar("XNYS")
    expected = dt.date(2026, 11, 30)
    bars = [
        _bar(dt.datetime(2026, 11, 30, 15, 55, tzinfo=ET), 600.00),
        _bar(dt.datetime(2026, 11, 30, 16, 15, tzinfo=ET), 598.50),
        _bar(dt.datetime(2026, 11, 30, 18, 20, tzinfo=ET), 597.00),
    ]
    during_rth = dt.datetime(2026, 11, 30, 14, 0, tzinfo=ET)
    assert classify_extended_bar(bars, expected, 600.00, during_rth, cal) is None

    after_close = dt.datetime(2026, 11, 30, 19, 0, tzinfo=ET)
    quote = classify_extended_bar(bars, expected, 600.00, after_close, cal)
    assert quote is not None
    assert quote.session == "after_hours"
    assert quote.price == 597.00
    assert quote.change == -3.00

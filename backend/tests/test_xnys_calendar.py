"""Unit tests for the lazy O(1) XNYS calendar index."""

from __future__ import annotations

from datetime import date, datetime, timezone

import exchange_calendars as xcals

from domain.xnys_calendar import (
    get_xnys_calendar,
    is_period_completed,
    is_session_completed,
    recent_completed_session_dates,
    session_close,
    sessions_in_range,
)


def test_session_close_matches_exchange_calendars_for_regular_holiday_and_early_close():
    cal = xcals.get_calendar("XNYS")
    # Regular session, Thanksgiving holiday (closed), Black Friday (1pm ET early close), weekend
    for day in (date(2025, 11, 26), date(2025, 11, 27), date(2025, 11, 28), date(2025, 11, 29)):
        got = session_close(day)
        if cal.is_session(day):
            assert got == cal.session_close(day).to_pydatetime()
        else:
            assert got is None


def test_is_session_and_period_completed_respect_close_boundary():
    # 2025-11-28 (Black Friday) closes at 18:00 UTC (13:00 ET)
    before_close = datetime(2025, 11, 28, 17, 59, tzinfo=timezone.utc)
    at_close = datetime(2025, 11, 28, 18, 0, tzinfo=timezone.utc)
    assert is_session_completed(date(2025, 11, 28), before_close) is False
    assert is_session_completed(date(2025, 11, 28), at_close) is True
    assert is_period_completed(date(2025, 11, 24), date(2025, 11, 30), before_close) is False
    assert is_period_completed(date(2025, 11, 24), date(2025, 11, 30), at_close) is True
    # Pure weekend range has no sessions
    assert is_period_completed(date(2025, 11, 29), date(2025, 11, 30), at_close) is False


def test_sessions_in_range_and_recent_completed_match_calendar():
    cal = get_xnys_calendar()
    start, end = date(2025, 11, 20), date(2025, 12, 3)
    expected = tuple(ts.date() for ts in cal.sessions_in_range(start, end))
    assert sessions_in_range(start, end) == expected

    now = datetime(2025, 12, 3, 16, 0, tzinfo=timezone.utc)  # mid-session
    recent = recent_completed_session_dates(now, 5)
    assert len(recent) == 5
    assert recent[-1] == "2025-12-02"
    assert recent_completed_session_dates(now, 0) == []

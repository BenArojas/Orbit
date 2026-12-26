"""Daily memoization for XNYS regular-session open/close bounds."""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from domain.xnys_calendar import get_xnys_calendar

_ET = ZoneInfo("America/New_York")
_BOUNDS_BY_DAY: dict[date, tuple[datetime, datetime] | None] = {}
_CALENDAR = None


def _calendar():
    global _CALENDAR
    if _CALENDAR is None:
        _CALENDAR = get_xnys_calendar()
    return _CALENDAR


def cached_session_bounds(now: datetime) -> tuple[datetime, datetime] | None:
    """Return cached (open_utc, close_utc) for the ET date of `now`, or None on non-trading days."""
    if now.tzinfo is None:
        raise ValueError("An aware UTC clock is required")
    day = now.astimezone(_ET).date()
    if day in _BOUNDS_BY_DAY:
        return _BOUNDS_BY_DAY[day]
    cal = _calendar()
    if not cal.is_session(day):
        _BOUNDS_BY_DAY[day] = None
        return None
    bounds = (cal.session_open(day).to_pydatetime(), cal.session_close(day).to_pydatetime())
    if len(_BOUNDS_BY_DAY) > 64:
        _BOUNDS_BY_DAY.clear()
    _BOUNDS_BY_DAY[day] = bounds
    return bounds


def clear_session_clock_cache() -> None:
    _BOUNDS_BY_DAY.clear()

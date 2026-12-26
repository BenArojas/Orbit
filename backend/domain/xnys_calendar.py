"""Lazy, O(1)-lookup cache over the XNYS exchange calendar.

Avoids importing `exchange_calendars` (and transitively `pandas`) during
FastAPI startup and eliminates per-bar Pandas Timestamp / DatetimeIndex
overhead in hot bar-filtering and resampling loops.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from datetime import date, datetime, timezone
from functools import lru_cache
from typing import Any
from zoneinfo import ZoneInfo

_ET = ZoneInfo("America/New_York")


@dataclass(frozen=True)
class _XnysIndex:
    sessions: tuple[date, ...]
    closes: dict[date, datetime]


@lru_cache(maxsize=1)
def get_xnys_calendar() -> Any:
    """Lazily import exchange_calendars and return the XNYS calendar."""
    import exchange_calendars as xcals

    return xcals.get_calendar("XNYS")


@lru_cache(maxsize=1)
def _index() -> _XnysIndex:
    cal = get_xnys_calendar()
    schedule_closes = cal.schedule["close"]
    sessions_list: list[date] = []
    closes: dict[date, datetime] = {}
    utc = timezone.utc
    for session_ts, close_ts in zip(schedule_closes.index, schedule_closes):
        day = session_ts.date()
        close_dt = close_ts.to_pydatetime()
        if close_dt.tzinfo is None:
            close_dt = close_dt.replace(tzinfo=utc)
        sessions_list.append(day)
        closes[day] = close_dt
    return _XnysIndex(sessions=tuple(sessions_list), closes=closes)


def session_close(day: date) -> datetime | None:
    """Return the UTC close datetime for an XNYS session date, or None."""
    return _index().closes.get(day)


def is_session_completed(day: date, now: datetime) -> bool:
    """True when `day` is an XNYS session whose official close is <= `now`."""
    close_dt = _index().closes.get(day)
    return close_dt is not None and close_dt <= now


def sessions_in_range(start: date, end: date) -> tuple[date, ...]:
    """Return all XNYS session dates in the inclusive interval [start, end]."""
    idx = _index()
    lo = bisect_left(idx.sessions, start)
    hi = bisect_right(idx.sessions, end)
    return idx.sessions[lo:hi]


def is_period_completed(start: date, end: date, now: datetime) -> bool:
    """True when [start, end] has at least one XNYS session and its final session closed <= `now`."""
    idx = _index()
    lo = bisect_left(idx.sessions, start)
    hi = bisect_right(idx.sessions, end)
    if lo >= hi:
        return False
    return idx.closes[idx.sessions[hi - 1]] <= now


def recent_completed_session_dates(now: datetime, count: int) -> list[str]:
    """Return ISO strings for the most recent `count` completed XNYS sessions."""
    if count <= 0:
        return []
    idx = _index()
    today = now.astimezone(_ET).date()
    hi = bisect_right(idx.sessions, today)
    if hi > 0 and idx.closes[idx.sessions[hi - 1]] > now:
        hi -= 1
    lo = max(0, hi - count)
    return [day.isoformat() for day in idx.sessions[lo:hi]]

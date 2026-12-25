"""In-memory and SQLite-backed bar/earliest-timestamp caches with delta-fetch and resampling."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from domain.xnys_calendar import get_xnys_calendar

from domain.bar_resampler import has_split_adjustment, resample_daily_bars

_ET = ZoneInfo("America/New_York")
_CACHEABLE_BAR_SIZES = frozenset({"1 day", "1 week", "1 month"})
_CAL = None


def _calendar():
    global _CAL
    if _CAL is None:
        _CAL = get_xnys_calendar()
    return _CAL


def completed_session_key(now: datetime) -> str:
    """Cache bucket key that rolls over once each ET regular session closes (16:05 ET)."""
    et = now.astimezone(_ET)
    phase = "post" if (et.hour, et.minute) >= (16, 5) else "pre"
    return f"{et.date().isoformat()}:{phase}"


def last_completed_session_date(now: datetime) -> date:
    """Most recent XNYS session date whose regular close + 5 min has elapsed."""
    et = now.astimezone(_ET)
    today = et.date()
    cal = _calendar()
    sessions = cal.sessions_in_range(today - timedelta(days=14), today)
    for session in reversed(sessions):
        close = cal.session_close(session).to_pydatetime().astimezone(_ET)
        if close + timedelta(minutes=5) <= et:
            return session.date()
    return today - timedelta(days=1)


def duration_to_days(duration: str) -> int:
    match = re.fullmatch(r"\s*(\d+)\s*([DWMYdwmy])\s*", duration)
    if not match:
        return 365
    count, unit = int(match[1]), match[2].upper()
    return count * {"D": 1, "W": 7, "M": 31, "Y": 365}[unit]


def slice_bars_for_duration(bars: list[dict], duration: str, now: datetime) -> list[dict]:
    cutoff = now.astimezone(timezone.utc) - timedelta(days=duration_to_days(duration) + 5)
    cutoff_ms = int(cutoff.timestamp() * 1000)
    return [b for b in bars if b["t"] >= cutoff_ms]


def merge_daily_bars(existing: list[dict], fresh: list[dict]) -> list[dict]:
    by_day: dict[str, dict] = {}
    for bar in existing:
        day = datetime.fromtimestamp(bar["t"] / 1000, timezone.utc).date().isoformat()
        by_day[day] = bar
    for bar in fresh:
        day = datetime.fromtimestamp(bar["t"] / 1000, timezone.utc).date().isoformat()
        by_day[day] = bar
    return [by_day[k] for k in sorted(by_day.keys())]


class TwsHistoryCache:
    """Session-scoped cache cleared on broker disconnect; never caches intraday bars."""

    def __init__(self) -> None:
        self._earliest: dict[int, datetime | None] = {}
        self._bars: dict[tuple[int, str, str, str], dict] = {}
        self._daily_latest: dict[tuple[int, str], tuple[int, list[dict]]] = {}

    def get_earliest(self, conid: int) -> tuple[bool, datetime | None]:
        if conid in self._earliest:
            return True, self._earliest[conid]
        return False, None

    def set_earliest(self, conid: int, value: datetime | None) -> None:
        self._earliest[conid] = value

    def get_bars(self, conid: int, duration: str, bar_size: str, session_key: str) -> dict | None:
        if bar_size not in _CACHEABLE_BAR_SIZES:
            return None
        direct = self._bars.get((conid, duration, bar_size, session_key))
        if direct is not None:
            return direct
        if bar_size == "1 day":
            wider = self._daily_latest.get((conid, session_key))
            if wider is not None and wider[0] >= duration_to_days(duration):
                sliced = slice_bars_for_duration(wider[1], duration, datetime.now(timezone.utc))
                if sliced:
                    return {
                        "data": sliced, "source": "tws", "outside_rth": False,
                        "coverage": {
                            "requested_duration": duration, "bar_size": bar_size, "bars": len(sliced),
                            "first_bar_at": sliced[0]["t"], "last_bar_at": sliced[-1]["t"],
                            "earliest_data_at": None,
                            "window_high": max(b["h"] for b in sliced),
                            "ath": None, "ath_status": "unknown", "reason": None,
                        },
                    }
        return None

    def get_daily_for_resample(self, conid: int, duration: str, session_key: str) -> list[dict] | None:
        wider = self._daily_latest.get((conid, session_key))
        if wider is not None and wider[0] >= duration_to_days(duration):
            return slice_bars_for_duration(wider[1], duration, datetime.now(timezone.utc))
        return None

    def set_bars(self, conid: int, duration: str, bar_size: str, session_key: str, payload: dict) -> None:
        if bar_size not in _CACHEABLE_BAR_SIZES or not payload.get("data"):
            return
        self._bars[(conid, duration, bar_size, session_key)] = payload
        if bar_size == "1 day":
            days = duration_to_days(duration)
            prev = self._daily_latest.get((conid, session_key))
            if prev is None or days >= prev[0]:
                self._daily_latest[(conid, session_key)] = (days, list(payload["data"]))

    def clear(self) -> None:
        self._earliest.clear()
        self._bars.clear()
        self._daily_latest.clear()


def _completed_only(bars: list[dict], last_closed: date) -> list[dict]:
    return [
        b for b in bars
        if datetime.fromtimestamp(b["t"] / 1000, timezone.utc).date() <= last_closed
    ]


async def _persist_daily_bars(storage, conid: int, bars: list[dict], last_closed: date, *, replace: bool) -> None:
    completed = _completed_only(bars, last_closed)
    if replace:
        await storage.replace_daily_bars(conid, completed)
    elif completed:
        await storage.upsert_daily_bars(conid, completed)


async def fetch_daily_with_sqlite(
    storage,
    conid: int,
    duration: str,
    now: datetime,
    fetch_fn,
) -> list[dict]:
    """Read persistent SQLite daily bars, fetching only a delta and never persisting partial bars."""
    if storage is None or not hasattr(storage, "load_daily_bars"):
        return await fetch_fn(duration)
    needed_days = duration_to_days(duration)
    target_start = (now.astimezone(timezone.utc) - timedelta(days=needed_days)).date()
    last_closed = last_completed_session_date(now)
    cached = await storage.load_daily_bars(conid)
    gap: int | None = None
    if cached.bars and cached.last_bar_date:
        first_cached = datetime.fromtimestamp(cached.bars[0]["t"] / 1000, timezone.utc).date()
        last_cached = date.fromisoformat(cached.last_bar_date)
        covers_start = first_cached <= target_start + timedelta(days=14)
        if not covers_start and cached.earliest_at is not None:
            earliest_day = datetime.fromtimestamp(cached.earliest_at / 1000, timezone.utc).date()
            covers_start = first_cached <= earliest_day + timedelta(days=7)
        gap = (last_closed - last_cached).days
        if covers_start and gap <= 0:
            return slice_bars_for_duration(cached.bars, duration, now)
        if covers_start and 1 <= gap <= 30:
            delta = await fetch_fn(f"{min(gap + 5, 35)} D")
            if not has_split_adjustment(cached.bars[-5:], delta):
                merged = merge_daily_bars(cached.bars, delta)
                await _persist_daily_bars(storage, conid, delta, last_closed, replace=False)
                return slice_bars_for_duration(merged, duration, now)
            full = await fetch_fn(duration)
            await _persist_daily_bars(storage, conid, full, last_closed, replace=True)
            return full
    full = await fetch_fn(duration)
    if full:
        needs_replace = bool(cached.bars) and (
            has_split_adjustment(cached.bars, full) or (gap is not None and gap > 30)
        )
        await _persist_daily_bars(storage, conid, full, last_closed, replace=needs_replace)
    return full


def can_resample_locally(duration: str, bar_size: str) -> bool:
    return bar_size == "1 week" or (bar_size == "1 month" and duration_to_days(duration) <= 1825)


def resample_from_daily(daily_bars: list[dict], bar_size: str, now: datetime) -> list[dict]:
    return resample_daily_bars(daily_bars, bar_size, now=now)  # type: ignore[arg-type]

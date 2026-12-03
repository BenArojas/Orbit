"""In-memory completed-session bar and earliest-timestamp caches for TWS reads."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

_ET = ZoneInfo("America/New_York")
_CACHEABLE_BAR_SIZES = frozenset({"1 day", "1 week", "1 month"})


def completed_session_key(now: datetime) -> str:
    """Cache bucket key that rolls over once each ET regular session closes (16:05 ET)."""
    et = now.astimezone(_ET)
    phase = "post" if (et.hour, et.minute) >= (16, 5) else "pre"
    return f"{et.date().isoformat()}:{phase}"


class TwsHistoryCache:
    """Session-scoped cache cleared on broker disconnect; never caches intraday bars."""

    def __init__(self) -> None:
        self._earliest: dict[int, datetime | None] = {}
        self._bars: dict[tuple[int, str, str, str], dict] = {}

    def get_earliest(self, conid: int) -> tuple[bool, datetime | None]:
        if conid in self._earliest:
            return True, self._earliest[conid]
        return False, None

    def set_earliest(self, conid: int, value: datetime | None) -> None:
        self._earliest[conid] = value

    def get_bars(self, conid: int, duration: str, bar_size: str, session_key: str) -> dict | None:
        if bar_size not in _CACHEABLE_BAR_SIZES:
            return None
        return self._bars.get((conid, duration, bar_size, session_key))

    def set_bars(self, conid: int, duration: str, bar_size: str, session_key: str, payload: dict) -> None:
        if bar_size not in _CACHEABLE_BAR_SIZES or not payload.get("data"):
            return
        self._bars[(conid, duration, bar_size, session_key)] = payload

    def clear(self) -> None:
        self._earliest.clear()
        self._bars.clear()

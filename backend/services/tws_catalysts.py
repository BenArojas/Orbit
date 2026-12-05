"""IBKR WSH corporate event and historical news reader (adapter boundary)."""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

log = logging.getLogger("services.tws_catalysts")


def _extract_wsh_dates(raw_json: str) -> tuple[str | None, str | None]:
    try:
        parsed = json.loads(raw_json)
    except (TypeError, ValueError):
        return None, None
    events = parsed if isinstance(parsed, list) else parsed.get("data", []) if isinstance(parsed, dict) else []
    today = datetime.now(timezone.utc).date().isoformat()
    earnings: list[str] = []
    dividends: list[str] = []
    for ev in events:
        if not isinstance(ev, dict):
            continue
        ev_type = str(ev.get("eventType") or ev.get("type") or "").lower()
        ev_date = str(ev.get("date") or ev.get("eventDate") or "")[:10]
        if len(ev_date) != 10 or ev_date < today:
            continue
        if "earn" in ev_type:
            earnings.append(ev_date)
        elif "div" in ev_type:
            dividends.append(ev_date)
    return (min(earnings) if earnings else None), (min(dividends) if dividends else None)


class TwsCatalysts:
    """Safely queries IBKR WSH events and 24h historical news without leaking ib_async types."""

    def __init__(self, adapter: Any) -> None:
        self._a = adapter
        self._wsh_unavailable = False

    async def fetch_wsh_dates(self, conid: int) -> tuple[str | None, str | None] | None:
        """Return (earnings_date, ex_dividend_date) from IBKR WSH, or None if unavailable."""
        if self._wsh_unavailable or not self._a.is_connected():
            return None
        ib = self._a._ib
        req_wsh = getattr(ib, "getWshEventDataAsync", None) or getattr(ib, "reqWshEventDataAsync", None)
        if not callable(req_wsh):
            return None
        try:
            from ib_async import WshEventData
            data = WshEventData(conId=int(conid), totalLimit=10)
            res = await asyncio.wait_for(req_wsh(data), timeout=3.0)
            raw = res if isinstance(res, str) else getattr(res, "dataJson", None)
            if not raw:
                return None
            return _extract_wsh_dates(raw)
        except Exception as exc:
            msg = str(exc)
            if any(code in msg for code in ("10276", "10277", "321")):
                self._wsh_unavailable = True
            log.debug("WSH unavailable for conid %s: %s", conid, exc)
            return None

    async def fetch_recent_news(self, conid: int) -> tuple[int, str | None] | None:
        """Return (headline_count_24h, latest_headline) from IBKR historical news, or None."""
        if not self._a.is_connected():
            return None
        ib = self._a._ib
        req_news = getattr(ib, "reqHistoricalNewsAsync", None)
        if not callable(req_news):
            return None
        now = datetime.now(timezone.utc)
        start = (now - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
        end = now.strftime("%Y-%m-%d %H:%M:%S")
        try:
            providers_fn = getattr(ib, "reqNewsProvidersAsync", None)
            providers = await asyncio.wait_for(providers_fn(), timeout=2.0) if callable(providers_fn) else []
            codes = "+".join(getattr(p, "code", "") for p in (providers or []) if getattr(p, "code", ""))
            if not codes:
                return None
            items = await asyncio.wait_for(req_news(int(conid), codes, start, end, 5), timeout=3.0)
            if items is None:
                return None
            headline = getattr(items[0], "headline", None) if items else None
            return len(items), headline
        except Exception as exc:
            log.debug("Historical news unavailable for conid %s: %s", conid, exc)
            return None

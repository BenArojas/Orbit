"""Earnings, dividend, and news catalyst service with IBKR primary + SQLite daily fallback."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import date, datetime, timezone
from typing import Any

import httpx

from models.catalysts import CatalystSnapshot

log = logging.getLogger("services.catalyst_service")

CalendarFetcher = Callable[[str], Awaitable[dict[str, str | None] | None]]


def _days_until(iso_date: str | None, today: date) -> int | None:
    if not iso_date:
        return None
    try:
        return (date.fromisoformat(iso_date[:10]) - today).days
    except ValueError:
        return None


async def _default_free_calendar_fetch(symbol: str) -> dict[str, str | None] | None:
    """Lightweight free earnings/dividend date lookup via public Nasdaq summary endpoint."""
    url = f"https://api.nasdaq.com/api/quote/{symbol.upper()}/summary?assetclass=stocks"
    headers = {"User-Agent": "Orbit/1.0", "Accept": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.get(url, headers=headers)
            if resp.status_code != 200:
                return None
            summary = resp.json().get("data", {}).get("summaryData", {})
            ex_div = _parse_us_date(summary.get("ExDividendDate", {}).get("value"))
            earn_url = f"https://api.nasdaq.com/api/company/{symbol.upper()}/earnings-date"
            earn_resp = await client.get(earn_url, headers=headers)
            earn_date = None
            if earn_resp.status_code == 200:
                ann = earn_resp.json().get("data", {}).get("announcement", "")
                earn_date = _parse_announcement_date(ann)
            if earn_date is None and ex_div is None:
                return None
            return {"earnings_date": earn_date, "ex_dividend_date": ex_div}
    except Exception as exc:
        log.debug("Free calendar lookup failed for %s: %s", symbol, exc)
        return None


def _parse_us_date(raw: Any) -> str | None:
    text = str(raw or "").strip()
    if not text or text.upper() == "N/A":
        return None
    for fmt in ("%b %d, %Y", "%m/%d/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _parse_announcement_date(raw: Any) -> str | None:
    text = str(raw or "")
    for token_idx in range(len(text)):
        chunk = text[token_idx:token_idx + 12].strip(" .,")
        parsed = _parse_us_date(chunk)
        if parsed:
            return parsed
    return None


def evaluate_orb_catalyst(
    snapshot: CatalystSnapshot | None,
    *,
    gap_pct: float | None = None,
) -> tuple[bool | None, str]:
    """Return (passed_or_none, detail) for ORB's news_or_earnings_gap rule."""
    if snapshot is not None:
        if snapshot.days_to_earnings is not None and -1 <= snapshot.days_to_earnings <= 1:
            return True, f"Earnings catalyst ({snapshot.earnings_date})"
        if snapshot.recent_news_count_24h is not None and snapshot.recent_news_count_24h > 0:
            return True, snapshot.latest_headline or f"{snapshot.recent_news_count_24h} recent headlines"
    if gap_pct is not None and abs(gap_pct) >= 2.0:
        return True, f"Opening gap {gap_pct:+.1f}%"
    has_any_source = (
        (snapshot is not None and snapshot.source != "unavailable")
        or (snapshot is not None and snapshot.recent_news_count_24h is not None)
        or (gap_pct is not None)
    )
    if has_any_source:
        return False, "No earnings, news, or >=2% gap catalyst detected"
    return None, "Catalyst data unavailable"


class CatalystService:
    """Fetches and daily-caches earnings, dividends, and 24h news with honest unavailable labeling."""

    def __init__(
        self,
        adapter: Any,
        db: Any,
        *,
        calendar_fetcher: CalendarFetcher | None = None,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self.adapter = adapter
        self.db = db
        self._calendar_fetcher = calendar_fetcher or _default_free_calendar_fetch
        self._now = now_fn or (lambda: datetime.now(timezone.utc))

    async def _fetch_live_record(self, conid: int, sym: str) -> dict[str, Any]:
        wsh = getattr(self.adapter, "_catalysts", None)
        wsh_dates = await wsh.fetch_wsh_dates(conid) if wsh is not None else None
        news_info = await wsh.fetch_recent_news(conid) if wsh is not None else None
        payload = {
            "recent_news_count_24h": news_info[0] if news_info is not None else None,
            "latest_headline": news_info[1] if news_info is not None else None,
        }
        if wsh_dates is not None:
            earn_date, div_date = wsh_dates
            return {
                "earnings_date": earn_date, "ex_dividend_date": div_date,
                "earnings_status": "available" if earn_date else "none_scheduled",
                "dividend_status": "available" if div_date else "none_scheduled",
                "source": "ibkr_wsh", "payload": payload,
            }
        fallback = await self._calendar_fetcher(sym) if sym and not sym.isdigit() else None
        if fallback:
            earn_date, div_date = fallback.get("earnings_date"), fallback.get("ex_dividend_date")
            return {
                "earnings_date": earn_date, "ex_dividend_date": div_date,
                "earnings_status": "available" if earn_date else "unavailable",
                "dividend_status": "available" if div_date else "unavailable",
                "source": "calendar_cache", "payload": payload,
            }
        return {
            "earnings_date": None, "ex_dividend_date": None,
            "earnings_status": "unavailable", "dividend_status": "unavailable",
            "source": "ibkr_news" if news_info is not None else "unavailable", "payload": payload,
        }

    async def get_catalyst(self, conid: int, symbol: str | None = None) -> CatalystSnapshot:
        now = self._now()
        today = now.date()
        today_iso = today.isoformat()
        sym = (symbol or "").upper()
        if not sym:
            meta = await self.db.get_cached_contract_metadata(conid)
            sym = str((meta or {}).get("symbol") or conid).upper()
        cached = await self.db.get_cached_catalyst(conid)
        if cached and cached["fetched_date"] == today_iso:
            return self._snapshot_from_record(conid, sym, cached, today, now)
        record = await self._fetch_live_record(conid, sym)
        if record["source"] != "unavailable":
            await self.db.upsert_cached_catalyst(
                conid=conid, symbol=sym, fetched_date=today_iso, **record,
            )
        return self._snapshot_from_record(conid, sym, record, today, now)

    def _snapshot_from_record(
        self,
        conid: int,
        symbol: str,
        record: dict[str, Any],
        today: date,
        now: datetime,
    ) -> CatalystSnapshot:
        earn_date = record.get("earnings_date")
        div_date = record.get("ex_dividend_date")
        payload = record.get("payload") or {}
        snap = CatalystSnapshot(
            conid=conid,
            symbol=symbol,
            earnings_date=earn_date,
            days_to_earnings=_days_until(earn_date, today),
            earnings_status=record.get("earnings_status", "unavailable"),
            ex_dividend_date=div_date,
            days_to_dividend=_days_until(div_date, today),
            dividend_status=record.get("dividend_status", "unavailable"),
            recent_news_count_24h=payload.get("recent_news_count_24h"),
            latest_headline=payload.get("latest_headline"),
            source=record.get("source", "unavailable"),
            as_of=now.isoformat(),
            note="Catalyst calendar unavailable from IBKR and fallback feed." if record.get("source") == "unavailable" else None,
        )
        passed, _ = evaluate_orb_catalyst(snap)
        return snap.model_copy(update={"has_orb_catalyst": passed})

    async def get_batch(self, items: list[tuple[int, str | None]]) -> dict[str, CatalystSnapshot]:
        results = await asyncio.gather(
            *(self.get_catalyst(conid, sym) for conid, sym in items),
            return_exceptions=True,
        )
        out: dict[str, CatalystSnapshot] = {}
        now_iso = self._now().isoformat()
        for (conid, sym), res in zip(items, results):
            if isinstance(res, CatalystSnapshot):
                out[str(conid)] = res
            else:
                out[str(conid)] = CatalystSnapshot(
                    conid=conid,
                    symbol=(sym or str(conid)).upper(),
                    source="unavailable",
                    as_of=now_iso,
                    note="Catalyst lookup failed.",
                )
        return out

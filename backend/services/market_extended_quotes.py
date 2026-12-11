"""Display-only pre-market and after-hours index quotes for Market overview."""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import math
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from models.market_assessment import MarketExtendedQuote, MarketInstrumentEvidence

log = logging.getLogger("parallax.services.market_extended_quotes")
EASTERN = ZoneInfo("America/New_York")
MAX_FUTURE_SKEW = dt.timedelta(seconds=90)


def _positive_price(value: Any) -> float | None:
    try:
        price = float(value)
    except (TypeError, ValueError):
        return None
    return price if math.isfinite(price) and price > 0 else None


def _bar_timestamp(value: Any) -> dt.datetime | None:
    try:
        number = int(value)
        seconds = number / 1000 if abs(number) > 10_000_000_000 else number
        return dt.datetime.fromtimestamp(seconds, tz=dt.UTC)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _extended_quote(
    session: str,
    price: float,
    stamp: dt.datetime,
    reference_close: float | None,
) -> MarketExtendedQuote:
    change = price - reference_close if reference_close and reference_close > 0 else None
    change_pct = change / reference_close if change is not None and reference_close else None
    return MarketExtendedQuote(
        session=session,
        price=price,
        timestamp=int(stamp.timestamp()),
        change=change,
        change_percent=change_pct,
    )


def _latest_bar_in_window(
    bars: list[dict],
    day: dt.date,
    *,
    before: dt.datetime | None = None,
    at_or_after: dt.datetime | None = None,
    now_utc: dt.datetime,
) -> tuple[dt.datetime, float] | None:
    best: tuple[dt.datetime, float] | None = None
    for row in bars:
        if not isinstance(row, dict):
            continue
        stamp = _bar_timestamp(row.get("t"))
        price = _positive_price(row.get("c"))
        if stamp is None or price is None or stamp > now_utc + MAX_FUTURE_SKEW:
            continue
        if stamp.astimezone(EASTERN).date() != day:
            continue
        if before is not None and stamp >= before:
            continue
        if at_or_after is not None and stamp < at_or_after:
            continue
        if best is None or stamp > best[0]:
            best = (stamp, price)
    return best


def classify_extended_bar(
    bars: list[dict],
    expected_session: dt.date,
    reference_close: float | None,
    now: dt.datetime,
    calendar: Any,
) -> MarketExtendedQuote | None:
    """Select the latest pre-market or after-hours TRADES bar outside RTH."""
    now_et = now.astimezone(EASTERN)
    now_utc = now_et.astimezone(dt.UTC)
    today = now_et.date()

    if calendar.is_session(pd.Timestamp(today)):
        today_open = calendar.session_open(pd.Timestamp(today)).to_pydatetime().astimezone(dt.UTC)
        today_close = calendar.session_close(pd.Timestamp(today)).to_pydatetime().astimezone(dt.UTC)
        if today_open <= now_utc < today_close:
            return None
        if now_utc < today_open:
            pre = _latest_bar_in_window(bars, today, before=today_open, now_utc=now_utc)
            if pre is not None:
                return _extended_quote("pre_market", pre[1], pre[0], reference_close)

    if calendar.is_session(pd.Timestamp(expected_session)):
        expected_close = calendar.session_close(pd.Timestamp(expected_session)).to_pydatetime().astimezone(dt.UTC)
        if now_utc >= expected_close:
            after = _latest_bar_in_window(bars, expected_session, at_or_after=expected_close, now_utc=now_utc)
            if after is not None:
                return _extended_quote("after_hours", after[1], after[0], reference_close)
    return None


async def fetch_index_extended_quotes(
    ibkr: Any,
    indices: list[MarketInstrumentEvidence],
    expected_session: dt.date,
    market_open: bool,
    now: dt.datetime,
    calendar: Any,
) -> dict[str, MarketExtendedQuote]:
    """Fetch display-only extended-hours prices for SPY/QQQ/IWM outside regular hours."""
    if market_open:
        return {}
    fetch_fn = getattr(ibkr, "extended_intraday_bars", None)
    if fetch_fn is None:
        return {}
    targets = [item for item in indices if item.conid is not None]
    if not targets:
        return {}
    results = await asyncio.gather(
        *(fetch_fn(item.conid) for item in targets),
        return_exceptions=True,
    )
    quotes: dict[str, MarketExtendedQuote] = {}
    for item, raw in zip(targets, results):
        if isinstance(raw, BaseException) or not isinstance(raw, dict):
            if isinstance(raw, BaseException):
                log.debug("Extended-hours bars unavailable for %s: %s", item.symbol, raw)
            continue
        bars = raw.get("data")
        if not isinstance(bars, list):
            continue
        quote = classify_extended_bar(bars, expected_session, item.close, now, calendar)
        if quote is not None:
            quotes[item.symbol] = quote
    return quotes
